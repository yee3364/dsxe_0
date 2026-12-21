import asyncio
import logging
from typing import Any

import httpx

from atguigu.app.services.auth import encode_access_token
from atguigu.app.services.chat import ChatService
from atguigu.common.event_loop import run_async
from atguigu.common.settings import get_settings
from atguigu.infrastructure.db import session_factory

logging.basicConfig(level=logging.INFO)

logger = logging.getLogger(__name__)


class AIWorker:

    async def start(self):

        logger.info('AI Worker已启动')

        # 轮询
        error_count = 0
        while True:

            try:
                claim_turn = await self._claim_process_turn()
                error_count = 0
            except Exception as exc:
                error_count += 1
                # 1、稍后重试(指数级退避：失败次数越多，睡的时间越长)
                # 睡眠时长公式：2**error_count
                await asyncio.sleep(min(2 ** error_count, 30))
                # 2、继续
                logger.exception('AIWorker调用错误')
                continue

            if not claim_turn:
                await asyncio.sleep(get_settings().ai_worker_poll_interval_ms / 1000)

    async def _claim_process_turn(self) -> bool:
        """
        领取轮次并处理：
        1、领取
        1.1 未领到，返回false
        1.2 领到，处理，返回true
        :return:
        """
        async with session_factory() as session:
            # 1、领取
            # 1.1 实例化ChatService组件
            chat_service = ChatService(session)

            # 1.2 领取轮次
            claimed_turn = await chat_service.claim_turn_build_payload()

            if claimed_turn is None:
                return False

            claimed_turn, payload, user_id = claimed_turn

            # 2、调用ai_service
            ai_result, error = await self._call_ai_service(payload, user_id)

            # 3、结算轮次入库
            await chat_service.finish_turn(claimed_turn, ai_result, error)

            # 4、返回
            return True

    async def _call_ai_service(self,
                               payload: dict[str, Any],
                               user_id: str) -> tuple[dict[str, Any] | None, Exception | None]:
        """
        异步调用（1、磁盘文件读写；2、网络传输）AI Service
        """
        # 1、构建用户身份认证信息（Bearer jwt）
        access_token = encode_access_token(user_id)

        headers = {
            'Authorization':f'Bearer {access_token}',
            'X-Internal-Service-Token':get_settings().internal_service_token,
        }
        timeout = httpx.Timeout(get_settings().ai_timeout_seconds,connect=3)

        try:
            async with httpx.AsyncClient(timeout=timeout,trust_env=False) as client:
                response = await client.post(
                    f'{get_settings().ai_service_url}/internal/v1/agent/runs',
                    headers=headers,
                    json=payload,
                )
                response.raise_for_status()
                return response.json(),None
        except Exception as exc:
            logger.error(f'会话{payload['conversation_id']}调用AI Service失败：{exc}')
            return None,exc

async def main():
    await AIWorker().start()

if __name__ == '__main__':

    run_async(main())
