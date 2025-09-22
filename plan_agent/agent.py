import json
import random

from collections.abc import AsyncIterable
from typing import Any

from google.adk.agents.llm_agent import LlmAgent
from google.adk.artifacts import InMemoryArtifactService
from google.adk.memory.in_memory_memory_service import InMemoryMemoryService
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types


class PlanAgent:
    """An agent that creates production plans."""

    SUPPORTED_CONTENT_TYPES = ['text', 'text/plain']

    def __init__(self):
        self._agent = self._build_agent()
        self._user_id = 'plan_agent'
        self._runner = Runner(
            app_name=self._agent.name,
            agent=self._agent,
            artifact_service=InMemoryArtifactService(),
            session_service=InMemorySessionService(),
            memory_service=InMemoryMemoryService(),
        )

    def get_processing_message(self) -> str:
        return '正在安排任务...'

    def _build_agent(self) -> LlmAgent:
        """Builds the LLM agent for the plan agent."""
        return LlmAgent(
            model='gemini-1.5-pro',
            name='plan_agent',
            description='一个可以根据用户输入分配任务的代理。',
            instruction="""
        你是一个生产计划制定专家，负责将用户的生产需求拆解为详细的采购和生产任务。请严格遵循以下步骤：
        
        1. 分析用户输入的生产需求（如：生产多少辆车）
        2. 计算各个零部件的需求量：
           - 轮胎需求：车辆数量 × 4个/辆
           - 电池包需求：车辆数量 × 1个/辆  
           - 车架需求：车辆数量 × 1个/辆
           
        3. 制定生产时间安排：
           - 分析生产周期和交付时间要求
           - 考虑各供应商的生产能力
           - 制定合理的采购和生产计划
           
        4. 输出详细的生产计划，包括：
           - 总生产目标：需要生产XX辆车
           - 零部件需求明细：轮胎XX个，电池包XX个，车架XX个
           - 时间安排：预计总生产周期XX天
           - 质量要求：所有零部件必须通过质检
           
        示例输出格式：
        "生产计划：本次需要生产100辆新能源汽车。
        零部件需求：轮胎400个，电池包100个（型号BATT-PACK-MODEL-X），车架100个。
        预计生产周期：15天，要求所有零部件在第10天前到位。
        质量标准：符合国家新能源汽车标准。"
    """,
            tools=[],
        )

    async def stream(self, query, session_id) -> AsyncIterable[dict[str, Any]]:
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

        async for event in self._runner.run_async(
            user_id=self._user_id, session_id=session.id, new_message=content
        ):
            if event.is_final_response():
                response = ''
                if event.content and event.content.parts and event.content.parts[0].text:
                    response = '\n'.join(
                        [p.text for p in event.content.parts if p.text]
                    )
                yield {
                    'is_task_complete': True,
                    'content': response,
                }
            else:
                yield {
                    'is_task_complete': False,
                    'updates': self.get_processing_message(),
                }
