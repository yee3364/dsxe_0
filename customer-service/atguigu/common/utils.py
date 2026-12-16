from datetime import datetime, UTC
import uuid


def get_uid(prefix:str) ->str:
    """
    生成随机数
    :return:
    """
    return f'{prefix}_{uuid.uuid4().hex}'

def get_utcnow() -> datetime:
    """
    生成当前日期时间对象
    :return:
    """
    return datetime.now(tz=UTC)