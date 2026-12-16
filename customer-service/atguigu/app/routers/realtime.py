import asyncio
import logging
from typing import Any

from fastapi import APIRouter, WebSocket,status

from atguigu.app.services.auth import decode_access_token
from atguigu.infrastructure.redis_client import redis_client

logging.basicConfig(level=logging.INFO)

logger = logging.getLogger(__name__)


router = APIRouter(prefix='/api/v1', tags=['实时事件路由，充当redis订阅者'])

"""
1、负责专门接收ws协议的请求
2、该请求，只有前端的用户端、管理员端的客服会调用（管理员不调用）
3、请求发送很早，在各自角色的页面一加载时触发
"""


@router.websocket('/realtime')
async def realtime_endpoint(ws: WebSocket):
    """
    1、建立通道连接 websocket.accept()
    """
    # 1、与客户端建立通道连接
    await ws.accept()

    # 2、从通道获取用户认证信息（userr/staff）:{'type':'','token':'jwt的值'}
    try:
        user_info: dict[str, Any] = await ws.receive_json()

        # 3、获取令牌
        access_token = user_info['token']

        current_user = decode_access_token(access_token)
    except Exception as exc:
        logger.exception(f'获取用户信息失败，原因%s',str(exc))
        # 关闭通道
        await ws.close(code=status.WS_1008_POLICY_VIOLATION,reason='获取用户信息失败')
        # 退出
        return

    # 4、确定用户通道：用户id（用户角色：user_001 user_002 客服角色：staff）
    target_channel = current_user.user_id if current_user.role == 'user' else 'staff'

    # print(f'目标通道：{target_channel}')

    # 5、给通道推送在线数据（控制图标）
    await ws.send_json({'event_type': 'connected'})

    # 6、注册通道 订阅通道
    async with redis_client.pubsub() as pubsub:

        # 6.1 注册通道
        await pubsub.subscribe(target_channel)

        # 6.2 订阅通道数据
        async def forward_event():
            """
            负责将redis通道的数据转发到ws通道
            """
            async for message in pubsub.listen():
                if message['type'] == 'message':
                    # 6.3 只留业务数据
                    data = message['data']
                    print(f'消息内容：{data}')
                    # 6.4 推送到前端
                    await ws.send_text(data)

        async def disconnected():
            """
            只想感知前端是否关闭了通道，不获取数据
            """
            while True:
                await ws.receive_text()

        # 并发启动两个协程任务，并且返回两个协程任务对象列表
        tasks = [asyncio.create_task(forward_event()),
                 asyncio.create_task(disconnected())]

        # 监视两个协程任务（只要发现任意一个协程任务做完或者出现了异常）,FIRST指任意一个
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)

        for pd in pending:  # for循环支持多个传入的协程任务
            pd.cancel()  # 取消：只是发送了一个要取消这个协程任务的信号 CancelError

        await asyncio.gather(*tasks, return_exceptions=True)

# 监视器：task1 task2（谁死谁活）
# 获取到活的任务，手动关闭（同生共死）（断线的意思）
