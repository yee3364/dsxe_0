"""
管理工具
"""
from enum import StrEnum

from langchain_core.tools import BaseTool

from atguigu.agent.harness.tool.definitions import search_products, get_product, list_orders, get_logistics, \
    list_after_sales, search_knowledge, load_skill


class ToolCategory(StrEnum):
    """
    工具类别，支持三类
    """

    BUSINESS = 'BUSINESS'
    KNOWLEDGE = 'KNOWLEDGE'
    GUIDANCE = 'GUIDANCE'  # 工具引导（引导类工具）


class ToolCatalog:
    """
    静态管理
    """

    def __init__(self, tools: list[tuple[ToolCategory, BaseTool]]):
        self.tools = [tool for _, tool in tools]
        self.name_to_category = {tool.name: category for category, tool in tools}

    def get_agent_tools(self) -> list[BaseTool]:
        """
        将所有工具（三类工具对象）返回给agent
        """
        return self.tools


    def get_tool_category(self,tool_name: str) -> ToolCategory:
        """
        根据工具名字获取工具类别
        """
        return self.name_to_category[tool_name]


TOOL_CATALOG = ToolCatalog(
    tools=[
        (ToolCategory.BUSINESS, search_products),
        (ToolCategory.BUSINESS, get_product),
        (ToolCategory.BUSINESS, list_orders),
        (ToolCategory.BUSINESS, get_logistics),
        (ToolCategory.BUSINESS, list_after_sales),
        (ToolCategory.BUSINESS, search_knowledge),
        (ToolCategory.KNOWLEDGE, search_knowledge),
        (ToolCategory.GUIDANCE, load_skill),
    ]
)
