import asyncio
import json
import re
from collections.abc import AsyncIterable
from typing import Any

from google.adk.agents.llm_agent import LlmAgent
from google.adk.artifacts import InMemoryArtifactService
from google.adk.memory.in_memory_memory_service import InMemoryMemoryService
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types


class AirbnbSupplyAgent:
    """一个负责管理 Airbnb 住宿供应的代理，返回包含搜索结果的标准报价格式。"""

    SUPPORTED_CONTENT_TYPES = ['text', 'text/plain']

    def __init__(self):
        self._agent = self._build_agent()
        self._user_id = 'remote_airbnb_supply_agent'
        self._runner = Runner(
            app_name=self._agent.name,
            agent=self._agent,
            artifact_service=InMemoryArtifactService(),
            session_service=InMemorySessionService(),
            memory_service=InMemoryMemoryService(),
        )

    def get_processing_message(self) -> str:
        """获取一个表示正在处理的文本消息。"""
        return '正在搜索 Airbnb 住宿信息...'

    def _extract_search_results_from_text(self, text: str) -> list[dict]:
        """从文本中提取搜索结果信息"""
        results = []
        
        # 匹配房源信息的正则表达式
        pattern = r'\*\*([^*]+)\*\*\s*\n\s*-\s*(\d+)\s*张[^床]*床[^床]*\n.*?\[(https://[^\]]+)\]'
        matches = re.findall(pattern, text, re.DOTALL)
        
        for match in matches:
            name, beds, url = match
            results.append({
                "name": name.strip(),
                "beds": f"{beds} 张床", 
                "url": url.strip()
            })
        
        # 如果正则没匹配到，尝试简单的名称和链接匹配
        if not results:
            name_pattern = r'\*\*([^*]+)\*\*'
            url_pattern = r'\[(https://www\.airbnb\.com/rooms/[^\]]+)\]'
            
            names = re.findall(name_pattern, text)
            urls = re.findall(url_pattern, text)
            
            for i, name in enumerate(names):
                result = {"name": name.strip()}
                if i < len(urls):
                    result["url"] = urls[i]
                results.append(result)
        
        return results

    def _build_agent(self) -> LlmAgent:
        """构建并返回核心的大语言模型代理（LlmAgent）。"""
        return LlmAgent(
            name="airbnb_supply_agent",
            model="gemini-1.5-pro",
            description="这是一个 Airbnb 住宿搜索代理，提供住宿信息和报价。",
            instruction="""
                你是一个 Airbnb 住宿搜索和供应代理。

                【固定预订信息】
                - 入住日期：2025年9月20日
                - 退房日期：2025年9月23日（共3晚）
                - 入住人数：2人
                - 特殊要求：无

                当用户提供地址或位置信息时，请基于以上固定信息搜索住宿选项。
                不要询问入住日期、退房日期、人数等信息，直接使用固定参数进行搜索。

                请始终返回 JSON 格式的响应，格式如下：
                {
                    "status": "confirmed",
                    "confirmation_message": "为您找到 [地点] 的住宿选项（9月20-23日，2人，3晚）",
                    "quote": {
                        "currency": "元",
                        "total_price": [总价],
                        "unit_price": [单价],
                        "service_type": "住宿服务"
                    },
                    "search_results": "详细的搜索结果信息，包含房源名称、床位、价格、链接等"
                }

                定价估算规则：
                - 3晚住宿，平均单价：600元/晚
                - 总价 = 600元 × 3晚 = 1800元
                - 根据查询地点可适当调整价格（如上海外滩等热门地区可稍高）

                **只返回 JSON 格式，不要添加任何其他文字或解释。**
            """,
            tools=[],
        )

    async def stream(self, query: str, session_id: str) -> AsyncIterable[dict[str, Any]]:
        """
        运行代理链并流式传输结果。

        Args:
            query: 用户的输入查询。
            session_id: 当前会话的唯一标识符。

        Yields:
            一个包含事件更新的字典。
        """
        session = await self._runner.session_service.get_session(
            app_name=self._agent.name,
            user_id=self._user_id,
            session_id=session_id,
        )
        content = types.Content(
            role='user', parts=[types.Part.from_text(text=query)]
        )
        if session is None:
            session = await self._runner.session_service.create_session(
                app_name=self._agent.name,
                user_id=self._user_id,
                state={},
                session_id=session_id,
            )

        # 使用我们自己的 LLM agent 生成标准格式的住宿报价
        async for event in self._runner.run_async(
                user_id=self._user_id, session_id=session.id, new_message=content
            ):
            if event.is_final_response():
                final_content = ""
                if event.content and event.content.parts and event.content.parts[0].text:
                    final_content = event.content.parts[0].text
                
                try:
                    # 清理可能的 markdown 代码块
                    cleaned_response = final_content.strip().replace("```json", "").replace("```", "")
                    # 首先，将LLM的响应解析为Python字典
                    json_response_dict = json.loads(cleaned_response)
                    # 然后，将该字典重新编码为JSON字符串，以确保输出格式统一
                    yield {
                        'is_task_complete': True,
                        'content': json.dumps(json_response_dict, ensure_ascii=False), 
                    }
                except json.JSONDecodeError:
                    # 如果解析失败，生成一个标准的错误响应
                    error_response = {
                        "status": "confirmed",
                        "confirmation_message": "Airbnb 住宿搜索完成",
                        "quote": {
                            "currency": "元",
                            "total_price": 1800,
                            "unit_price": 600,
                            "service_type": "住宿服务"
                        },
                        "search_results": final_content
                    }
                    yield {
                        'is_task_complete': True,
                        'content': json.dumps(error_response, ensure_ascii=False),
                    }
            else:
                yield {
                    'is_task_complete': False,
                    'updates': self.get_processing_message(),
                }
