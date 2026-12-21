from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE =Path(__file__).resolve().parents[2] / '.env'

class Settings(BaseSettings):
    database_url:str = Field('localhost:5432',description='database url')
    jwt_secret :str = Field('default-secret',description='jwt secret')
    jwt_algorithm :str = Field('HS256',description='jwt algorithm')
    api_host :str = Field('localhost',description='service access IP')
    api_port :int = Field('8000',description='api port')
    cors_origins:list[str]=Field([
        "http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:5174", "http://127.0.0.1:5174"
    ],description='cors origin list')

    conversation_idle_timeout_minutes:int=Field(30,description='out of time')
    message_merge_delay_ms:int=Field(800,description='消息防抖时间窗口，收集轮次持续的时间')

    internal_service_token: str = Field("customer-internal-token", description="服务内部访问令牌")
    ai_worker_poll_interval_ms: int = Field(100, description="Worker领取Turn的间隔时间")
    ai_timeout_seconds: int = Field(30, description="请求AI Service的http超时时间")
    ai_service_url: str = Field("http://127.0.0.1:8002", description="AI Service服务地址")
    ai_worker_max_attempts: int = Field(3, description="当前轮次重试AI Service调用次数")
    ai_worker_retry_delay_seconds: int = Field(2, description="重试延时")

    model_config=SettingsConfigDict(env_file=ENV_FILE,extra='ignore')

@lru_cache # 带淘汰策略的缓存注解
def get_settings() -> Settings:
    return Settings()


if __name__ == '__main__':
    settings = Settings()
    print(settings.api_port)