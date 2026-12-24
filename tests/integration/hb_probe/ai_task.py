"""Nur für Tests: KI-Attrappe mit einer belegten und einer erfundenen Aussage."""

from __future__ import annotations

import asyncio
import re
from typing import Any

from homeassistant.components import ai_task


class FakeAI(ai_task.AITaskEntity):
    """Merkt sich alle Anfragen, damit der Test sie auf Geheimnisse prüfen kann."""

    _attr_name = "Fake"
    _attr_unique_id = "hb_probe_fake"
    _attr_supported_features = ai_task.AITaskEntityFeature.GENERATE_DATA

    async def _async_generate_data(
        self, task: ai_task.GenDataTask, chat_log: Any
    ) -> ai_task.GenDataTaskResult:
        prompts = self.hass.data.setdefault("hb_probe_prompts", [])
        prompts.append(task.instructions)
        if self.hass.data.get("hb_probe_hang"):
            await asyncio.sleep(170)
        facts = re.findall(r"(?m)^\W*(F\d+)\W+(.+)$", task.instructions)
        number, text = next((f for f in facts if len(f[1]) > 40), ("F1", "Ohne Beleg."))
        fields = [str(key) for key in task.structure.schema] if task.structure else []
        data: dict[str, Any] = {}
        for name in fields:
            data[name] = (
                [{"text": text, "facts": number}, {"text": "Spart 99 Euro.", "facts": "F99"}]
                if name == "sentences"
                else ""
            )
        return ai_task.GenDataTaskResult(conversation_id=chat_log.conversation_id, data=data)
