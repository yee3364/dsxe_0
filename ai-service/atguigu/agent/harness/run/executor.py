import logging

import time
from typing import Any

from langchain_core.callbacks import UsageMetadataCallbackHandler
from langchain_core.messages import BaseMessage, AIMessage, HumanMessage
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException, status

from atguigu.agent.harness.run.context import RequestContext, build_message_context
from atguigu.agent.harness.validator.errors import AgentValidatedError
from atguigu.agent.harness.validator.jev import check_input
from atguigu.agent.harness.validator.validator import Validator, build_result
from atguigu.agent.llm.output import ReplyType
from atguigu.app.models.enums import AgentTraceStatus
from atguigu.app.models.models import AgentTrace
from atguigu.app.schemas import AgentRunPayload
from atguigu.common.settings import get_settings

logging.basicConfig(level=logging.INFO)

logger = logging.getLogger(__name__)


class AgentExecutor:

    def __init__(self, session: AsyncSession, agent: Any):
        self._session = session
        self._agent = agent
        self._validator = Validator(session)
        self._settings = get_settings()

    async def run_execute(self,
                          payload: AgentRunPayload,
                          access_token: str,
                          ) -> dict[str, Any]:
        """
        1、IO（session）
        2、计算（agent）
        """
        # 1、IO(初始化agent运行轨迹记录)
        # 1、构建AgentTrace记录
        agent_trace = AgentTrace(
            conversation_id=payload.conversation_id,
            status=AgentTraceStatus.RUNNING,
            model_name=self._settings.llm_model,
            prompt_version=self._settings.prompt_version,
        )

        # 1.2 添加
        self._session.add(agent_trace)

        # 1.3 提交(为了我们后续监控可以提前看到Agent是否成功)
        await self._session.commit()

        # 2、计算(推理)
        start_time = time.perf_counter()
        try:
            # 2.1 开始推理
            ai_result: dict[str, Any] =await self._execute_agent(payload, access_token, agent_trace)
        # 2.2 推理失败
        except Exception as exc:
            logger.exception(f'Agent运行失败，原因：{exc}')
            agent_trace.status = AgentTraceStatus.FAILED
            agent_trace.result = {'text': f'Agent运行失败，异常原因：{str(exc)}'}
            agent_trace.latency_ms = int((time.perf_counter() - start_time) * 1000)
            await self._session.commit()
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail='智能体服务出现异常')

        # 2.3 推理成功
        agent_trace.status = AgentTraceStatus.COMPLETED
        agent_trace.result = ai_result
        agent_trace.latency_ms = int((time.perf_counter() - start_time) * 1000)

        await self._session.commit()

        # 3、推理结果返回
        return ai_result

    async def _execute_agent(self,
                             payload: AgentRunPayload,
                             access_token: str,
                             agent_trace: AgentTrace
                             ) -> dict[str, Any]:
        """
        真正负责Agent，完成推理
        :param payload:
        :param access_token:
        :param agent_trace:
        :return:
        """
        usage_cb = UsageMetadataCallbackHandler()
        try:

            need_handoff,skill_code,jev_input_tokens,jev_output_tokens = await check_input(payload.current_messages)
            if need_handoff:
                return build_result(
                    ReplyType.REQUEST_HANDOFF,
                    text='已收到您的诉求，正在为您转接人工客服优先处理，请稍候。',
                    summary='用户要求转接人工客服或情绪较为焦急，请人工客服优先介入处理。'
                )

            # 1、构建上下文
            # 1.1 构建消息上下文
            standard_messages: list[BaseMessage] = build_message_context(payload)
            # 1.2 构建请求上下文
            context = RequestContext(access_token=access_token, trace_id=agent_trace.id)
            # 2、核心推理逻辑（调用LLM/调用工具循环）

            for attempt in range(self._settings.agent_max_attempts):
                # 2.1 真正的推理
                state_result: dict[str, Any] =await self._agent.ainvoke(
                    {'messages': standard_messages, 'skill_code': skill_code},
                    context=context,
                    config={'callbacks': [usage_cb]})
                _update_model_name(agent_trace, state_result['messages'])
                # 2.2 校验
                try:
                    return await self._validator.validate(
                        agent_out=state_result['structured_response'],
                        trace_id=agent_trace.id,
                        skill_code=state_result.get('skill_code')
                    )
                except AgentValidatedError as exc:
                    if attempt == self._settings.agent_max_attempts - 1:
                        raise exc

                    # 技能延续（不传，需要重新调用skill_code，多一次LLM调用）
                    skill_code = state_result.get('skill_code')
                    # 消息延续（上一次状态中的消息以及错误原因对应的消息），让LLM纠错重试
                    standard_messages = [
                        *state_result['messages'],
                        HumanMessage(content=f"上一次回复未通过校验：{exc}，请修正后重新回复。")
                    ]

        finally:
            # 4、计算token用量以及更新
            input_tokens, output_tokens = _summary_tokens(usage_cb)
            agent_trace.input_tokens = input_tokens
            agent_trace.output_tokens = output_tokens


def _summary_tokens(usage_cb: UsageMetadataCallbackHandler) -> tuple[int, int]:
    all_model_usage = list(usage_cb.usage_metadata.values())
    input_tokens = sum(usage_dict.get('input_tokens', 0) for usage_dict in all_model_usage)
    output_tokens = sum(usage_dict.get('output_tokens', 0) for usage_dict in all_model_usage)
    return input_tokens, output_tokens


def _update_model_name(agent_trace: AgentTrace,
                       messages: list[BaseMessage]):
    for message in reversed(messages):

        if isinstance(message, AIMessage):
            agent_trace.model_name = message.response_metadata.get('model_name') or agent_trace.model_name
            break
