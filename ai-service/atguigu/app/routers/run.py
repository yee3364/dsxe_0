"""
接入Agent完成运行推理
"""
from typing import Annotated, Any

from fastapi import APIRouter, Depends

from atguigu.app.dependencies import require_internal_service, UserInfoRole, AgentExecutorDep
from atguigu.app.schemas import AgentRunPayload

router = APIRouter(prefix='/internal/v1',tags=['AI Service的Agent路由'])

@router.post('/agent/runs')
async def start_run_endpoint(
        payload: AgentRunPayload,
        _: Annotated[None,Depends(require_internal_service)],
        user_info_role: UserInfoRole,
        agent_executor: AgentExecutorDep
                    ) -> dict[str, Any]:
    """
    FastAPI自动完成反序列化
    1、从请求体获取json字符串；
    2、将json格式字符串转换成指定的数据模型对象；
    2.1 字段缺失、字段类型的校验（可以自动转换）
    """
    return await agent_executor.run_execute(payload, user_info_role.access_token)

