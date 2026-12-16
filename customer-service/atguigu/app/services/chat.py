"""
有状态的组件，用类
无。。。。。。。方法
"""
from datetime import timedelta
from typing import Any

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from atguigu.app.models.enums import ConversationMode, TurnStatus, MessageRole
from atguigu.app.models.models import Message, Conversation, ConversationTurn
from atguigu.app.schemas import ChatMessageRequest
from atguigu.app.services.admin import AdminService
from atguigu.app.services.realtime import RealtimeService
from atguigu.common.settings import get_settings
from atguigu.common.utils import get_utcnow, get_uid
from atguigu.infrastructure.db import session_factory


class ChatService:

    def __init__(self, session: AsyncSession):
        self._session = session
        self._settings = get_settings()
        self.realtime_service = RealtimeService(session)
        self.admin_service = AdminService(session)

    async def get_chat_history(self, user_id: str) -> dict[str, Any]:
        """
        返回全量历史消息及恢复当前的会话模式
        {
        "conversation_id":str 当前用户活跃的ID,
        "conversation_mode":str 当前用户活跃会话的模式（恢复当前会话模式）
        "message":[] 当前用户所有会话下的消息
        }
        :param user_id:
        :return:
        """
        # 1、查询当前用户的全量历史消息（有效会话下的消息、关闭会话下的消息）
        stmt = select(Message).join(Conversation, Message.conversation_id == Conversation.id).where(
            Conversation.user_id == user_id,
        ).order_by(Message.id)

        # 2、执行SQL语句
        messages = (await self._session.scalars(stmt)).all()

        # 3、获取用户当前的活跃会话
        current_conversation = await self._get_create_conversation(user_id)

        await self._session.commit()

        # 4、返回
        return {
            'conversation_id': current_conversation.id,
            'conversation_mode': current_conversation.mode,
            'messages': [
                {
                    'conversation_id': message.conversation_id,
                    'role': message.role,
                    'content': message.content,
                }
                for message in messages
            ]
        }

    async def process_chat(self,
                           user_id: str,
                           payload: ChatMessageRequest
                           ):
        """
        处理对话聊天的逻辑 (写入数据到表中，无需返回值)，只做写操作
        :return:
        """
        # 1、消息去重
        # 1.1 定义SQL语句
        stmt = select(Message).where(Message.message_id == payload.message_id)

        # 1.2 执行SQL语句
        message = await self._session.scalar(stmt)

        # 1.3 判断数据库message表中是否存在该条消息
        if message:
            return

        # 2、确保一定返回一个有效会话
        conversation = await self._get_create_conversation(user_id)

        # 3、存储用户角色的消息
        # 3.1 构建Message数据模型实例对象
        message = Message(
            message_id=payload.message_id,
            conversation_id=conversation.id,
            role='USER',
            message_type=payload.type,
            content=payload.content,
        )

        # 3.2 添加，未提交
        self._session.add(message)

        # 3.3 更新当前会话的有效时间
        conversation.last_active_at = get_utcnow()

        # 4、消息根据会话模型分流
        if conversation.mode == ConversationMode.AI:
            # 4.1 向轮次表中插入状态是初始COLLECTION轮次的记录
            await self._create_turn(conversation)
        else:
            # 4.2 交给人工客服（QUEUED/HUMAN）-向realtime_events中插入一条事件
            self.realtime_service.add_event(message, conversation, notify_staff=True)

        # 5、统一提交
        await self._session.commit()

    async def _get_create_conversation(self, user_id: str) -> Conversation:
        """
        返回当前用户的有效会话(校验会话是否有效：如果有效可以直接返回；如果无效，关闭再创建有效会话并返回)
        :param self:
        :param user_id:
        :return:
        """
        # 1、查询当前用户有效的会话
        # 1.1 定义SQL语句
        stmt = select(Conversation).where(
            Conversation.user_id == user_id,
            Conversation.mode != ConversationMode.CLOSED
        ).with_for_update()

        # 1.2 执行SQL语句
        conversation = await self._session.scalar(stmt)

        # 2、判断是否查询到了
        if conversation:
            timeout = timedelta(minutes=self._settings.conversation_idle_timeout_minutes)
            # 2.1 会话模式是AI且当前会话已过期
            if conversation.mode == ConversationMode.AI and get_utcnow() - conversation.last_active_at >= timeout:
                # 2.1.1 将该会话修改为关闭模式
                conversation.mode = ConversationMode.CLOSED
            # 2.2 会话模式不是AI（QUEUED/HUMAN）或仍是AI模式但未过期，有效
            else:
                return conversation

        # 2.3 创建一个新的有效会话
        conversation = Conversation(id=get_uid('conv'), user_id=user_id, mode=ConversationMode.AI)

        # 3、加入
        self._session.add(conversation)

        # 4、返回
        return conversation

    async def _create_turn(self, conversation: Conversation) -> ConversationTurn:
        """
        复用/创建会话轮次
        :param self:
        :param conversation:
        :return:
        """
        # 1、查询初始状态轮次
        # 1.1 定义SQL语句
        stmt = select(ConversationTurn).where(
            ConversationTurn.conversation_id == conversation.id,
            ConversationTurn.status == TurnStatus.COLLECTING,
        )

        # 1.2 查询SQL语句
        turn = await self._session.scalar(stmt)

        # 2、不存在初始状态的轮次
        if turn is None:
            turn = ConversationTurn(
                conversation_id=conversation.id,
                status=TurnStatus.COLLECTING,
                collect_until=get_utcnow() + timedelta(
                    milliseconds=self._settings.message_merge_delay_ms
                )
            )
            self._session.add(turn)

        return turn

    async def claim_turn_build_payload(self) -> tuple[ConversationTurn, dict[str, Any], str] | None:
        """
        领取轮次，并构建二阶段的载荷数据
        返回：
        1、领取到的轮次；
        2、构建二阶段调用的ai_service需要的载荷数据；
        3、返回user_id
        :return:
        """
        # 1、领取轮次
        stmt = select(ConversationTurn).where(
            ConversationTurn.status == TurnStatus.COLLECTING,
            ConversationTurn.collect_until <= get_utcnow()
        ).order_by(ConversationTurn.created_at)

        claimed_turn = await self._session.scalar(stmt)

        if claimed_turn is None:
            return None

        # 2、查询会话
        conversation =await self._session.scalar(
            select(Conversation).where(Conversation.id == claimed_turn.conversation_id).with_for_update())

        # 3、修改轮次信息：轮次状态修改为RUNNING
        claimed_turn.status = TurnStatus.RUNNING
        claimed_turn.attempts += 1
        claimed_turn.snapshot_message_id = await self._get_latest_user_message_id(str(conversation.id))
        # 作用：1、为当前轮次固定消息充当边界条件；2、充当插话校验的条件

        # 3、固定轮次消息和历史消息（载荷数据）
        payload = await self._build_request_payload(claimed_turn, str(conversation.id))

        # 4、提交
        await self._session.commit()

        # 5、返回
        return claimed_turn, payload, str(conversation.user_id)

    async def _get_latest_user_message_id(self, conversation_id: str) -> int:
        """
        返回当前轮次对应会话下最新用户角色的消息ID
        :param conversation_id:
        :return:
        """
        stmt = select(func.max(Message.id).where(
            Message.conversation_id == conversation_id,
            Message.role == MessageRole.USER
        ))

        return await self._session.scalar(stmt)

    async def _build_request_payload(self,
                                     claimed_turn: ConversationTurn,
                                     conversation_id: str) -> dict[str, Any]:
        """
        构建三部分数据
        :return:
        """
        # 1、构建当前轮次的消息
        # 1.1 定义当前轮消息上限的SQL语句
        stmt = select(func.max(Message)).where(
            Message.conversation_id == conversation_id,
            Message.role != MessageRole.USER,
            Message.id < claimed_turn.snapshot_message_id
        )

        # 1.2 执行当前轮次上限SQL语句
        no_user_latest_message_id = await self._session.scalar(stmt) or 0

        # 1.3 定义当前轮次消息的SQL语句
        current_turn_message_stmt = select(Message).where(
            Message.conversation_id == conversation_id,
            Message.id > no_user_latest_message_id,
            Message.id <= claimed_turn.snapshot_message_id
        ).order_by(Message.id)

        # 1.4 执行当前轮次消息的SQL语句
        current_turn_messages = (await self._session.scalars(current_turn_message_stmt)).all()

        # 2、构建辅助当前任务推理的历史任务消息
        # 2.1 查询历史消息的SQL语句
        history_message_stmt = select(Message).where(
            Message.conversation_id == conversation_id,
            Message.id < current_turn_messages[0].id,
        ).order_by(Message.id.desc()).limit(30)

        # 2.2 执行历史消息的SQL语句
        history_messages = reversed((await self._session.scalars(history_message_stmt)).all())

        return {
            'conversation_id': conversation_id,
            'current_message': [
                {
                    'type': current_turn_message.message_type,
                    'content': current_turn_message.content
                }
                for current_turn_message in current_turn_messages
            ],
            'history_message': [
                {
                    'type': history_message.message_type,
                    'role': history_message.role,
                    'content': history_message.content
                }
                for history_message in history_messages
            ]
        }

    async def finish_turn(self,
                          claimed_turn: ConversationTurn,
                          ai_result: dict[str, Any] | None,
                          error: Exception | None):
        """
        结算轮次：
        1、判断用户是否插话（是否有资格）
        2、判断是否要重试、转人工、正常落库
        """
        # 1、查询会话
        conversation = await self._session.scalar(
            select(Conversation).where(Conversation.id == claimed_turn.conversation_id).with_for_update()
        )

        # 2、校验插话
        if claimed_turn.snapshot_message_id != await self._get_latest_user_message_id(claimed_turn.conversation_id):
            # 1.1 修改轮次状态为已作废
            claimed_turn.status = TurnStatus.SUPERSEDED

            # 1.2 提交
            await self._session.commit()

            # 1.3 退出
            return

        # 3、判断是否出现异常
        if error is not None:
            claimed_turn.status=TurnStatus.FAILED
            if claimed_turn.attempts >= get_settings().ai_worker_max_attempts:
                # 转人工兜底
                # 1) 初始化工单表记录
                self.admin_service.create_handoff(conversation,
                                                  summary=ai_result['AI 服务多次调用异常，系统自动降级转接人工客服'])

                # 2) 修改会话模式
                conversation.mode = ConversationMode.QUEUED

                # 3) 保存消息和实时事件
                self._save_ai_reply({'text': '当前智能助手正忙，已自动为您转接人工客服处理，请稍候。'}, conversation)

            else:
                # 继续重试
                # 1、退状态
                claimed_turn.status = TurnStatus.COLLECTING
                # 2、顺延轮次重试时间
                claimed_turn.collect_until = get_utcnow() + timedelta(
                    seconds=get_settings().ai_worker_retry_delay_seconds)

            # 提交
            await self._session.commit()

            # 退出
            return

        # 4、正常落库
        claimed_turn.status = TurnStatus.COMPLETED
        # 4.1 判断回复类型
        reply_type = ai_result['reply_type']

        # 4.2 回复类型是转人工
        if reply_type == 'REQUEST_HANDOFF':
            # 1) 初始化工单表记录
            self.admin_service.create_handoff(conversation, summary=ai_result['summary'])

            # 2) 修改会话模式
            conversation.mode = ConversationMode.QUEUED

        # 4.3 回复类型，不管是否转人工
        self._save_ai_reply(ai_result, conversation)

        await self._session.commit()

    def _save_ai_reply(self,
                       ai_result: dict[str, Any],
                       conversation: Conversation):
        """
        分别向消息表以及实时事件表中插入记录
        1、如果不转人工，只需将AI推理结果推送到用户端
        2、如果转人工，需通知后端（用户端看到转接提示）、客服端（客服前端调用刷新工单列表的而接口，让客服能够看到哪个用户创建了哪个工单）
        :return:
        """
        # 1) 保存ai_result到message表中
        message = Message(
            message_id=get_uid('msg'),
            conversation_id=conversation.id,
            role=MessageRole.AI,
            message_type='text',
            content=ai_result
        )

        self._session.add(message)

        # 2) 更新会话时间
        conversation.last_active_at = get_utcnow()

        # 3) 保存实时推送事件到realtime_events表
        self.realtime_service.add_event(message, conversation, notify_user=True,
                                        notify_staff=conversation.mode == ConversationMode.QUEUED)
