from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from atguigu.app.models.models import Conversation, Message, RealtimeEvent
from atguigu.common.utils import get_utcnow


class RealtimeService:

    def __init__(self, session: AsyncSession):
        self._session = session

    def add_event(self,
                  message: Message,
                  conversation: Conversation,
                  *,
                  notify_user: bool = False,
                  notify_staff: bool = False,
                  ):
        """
        通用实时事件通知方法，调用方法可以在任何需要给两个端展示数据的时候调用
        :param message:
        :param conversation:
        :param notify_user:
        :param notify_staff:
        :return:
        """
        # 1、确定目标通道
        target_channels = []
        if notify_user:
            target_channels.append(conversation.user_id)
        if notify_staff:
            target_channels.append('staff')

        # 2、确定通道数据
        channel_data = {
            'conversation': conversation.mode,  # 会话模式（服务于用户端右上角实时徽章变化）
            'role': message.role,  # 头像及气泡区位置，消息的角色
            'content': message.content  # 消息内容
        }

        # 3、插入
        for channel in target_channels:
            self._session.add(RealtimeEvent(target=channel, data=channel_data))


    async def claim_event(self):
        """
        查询未发布事件（每次只获取一条）
        """
        stmt=select(RealtimeEvent).where(RealtimeEvent.published_at.is_(None)).order_by(RealtimeEvent.created_at)

        return await self._session.scalar(stmt)

    async def mark_event(self,event: RealtimeEvent):

        event.published_at = get_utcnow()

        await self._session.commit()