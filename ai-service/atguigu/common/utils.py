from datetime import datetime, UTC
import uuid


def get_uid(prefix:str) ->str:
    """
    生成随机数
    """
    return f'{prefix}_{uuid.uuid4().hex}'

def get_utcnow() -> datetime:
    """
    生成当前日期时间对象
    :return:
    """
    return datetime.now(tz=UTC)

def normalize_resource_id(resource_id :str) ->str:
    """
    清洗业务ID（订单ID/商品ID）能够在发送请求调用电商服务接口时，根据ID找对
    只对被调用方支持的格式，在调用方清洗（后续可以做很多清洗）
    """

    return  resource_id.strip().upper().replace('-','_')