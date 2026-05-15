from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import List, Optional

import openai
from openai import Model

from autogpt.llm.base import CompletionModelInfo
from autogpt.logs import logger
from autogpt.singleton import Singleton


class ApiManager(metaclass=Singleton):
    def __init__(self):
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0
        self.total_api_calls = 0
        self.total_cost = 0
        self.total_budget = 0
        self.models: Optional[list[Model]] = None

    def reset(self):
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0
        self.total_api_calls = 0
        self.total_cost = 0
        self.total_budget = 0.0
        self.models = None

    def _write_tracker_files(
        self,
        *,
        prompt_tokens: int,
        completion_tokens: int,
        model: str,
        source: str,
    ) -> None:
        summary_file = os.getenv("REPAIR_AGENT_TOKEN_SUMMARY_FILE")
        events_file = os.getenv("REPAIR_AGENT_TOKEN_EVENTS_FILE")
        if not summary_file and not events_file:
            return

        timestamp = datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
        event_payload = {
            "timestamp": timestamp,
            "project": os.getenv("REPAIR_AGENT_PROJECT_NAME"),
            "bug_index": os.getenv("REPAIR_AGENT_BUG_INDEX"),
            "bug_key": os.getenv("REPAIR_AGENT_BUG_KEY"),
            "experiment_id": os.getenv("REPAIR_AGENT_EXPERIMENT_ID"),
            "source": source,
            "model": model,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
            "running_prompt_tokens": self.total_prompt_tokens,
            "running_completion_tokens": self.total_completion_tokens,
            "running_total_tokens": (
                self.total_prompt_tokens + self.total_completion_tokens
            ),
            "running_api_calls": self.total_api_calls,
            "running_total_cost": round(self.total_cost, 6),
        }

        if events_file:
            events_path = Path(events_file)
            events_path.parent.mkdir(parents=True, exist_ok=True)
            with events_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(event_payload, sort_keys=True) + "\n")

        if summary_file:
            summary_path = Path(summary_file)
            summary_path.parent.mkdir(parents=True, exist_ok=True)
            existing_summary = {}
            if summary_path.exists():
                try:
                    existing_summary = json.loads(summary_path.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    existing_summary = {}

            summary_payload = {
                **existing_summary,
                "project": os.getenv("REPAIR_AGENT_PROJECT_NAME"),
                "bug_index": os.getenv("REPAIR_AGENT_BUG_INDEX"),
                "bug_key": os.getenv("REPAIR_AGENT_BUG_KEY"),
                "experiment_id": os.getenv("REPAIR_AGENT_EXPERIMENT_ID"),
                "started_at": os.getenv("REPAIR_AGENT_BUG_STARTED_AT"),
                "last_updated": timestamp,
                "last_call": {
                    "source": source,
                    "model": model,
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": prompt_tokens + completion_tokens,
                },
                "totals": {
                    "api_calls": self.total_api_calls,
                    "prompt_tokens": self.total_prompt_tokens,
                    "completion_tokens": self.total_completion_tokens,
                    "total_tokens": (
                        self.total_prompt_tokens + self.total_completion_tokens
                    ),
                    "total_cost": round(self.total_cost, 6),
                },
            }
            temp_path = summary_path.with_suffix(summary_path.suffix + ".tmp")
            temp_path.write_text(
                json.dumps(summary_payload, indent=2, sort_keys=True),
                encoding="utf-8",
            )
            os.replace(temp_path, summary_path)

    def update_cost(self, prompt_tokens, completion_tokens, model, source="openai_api"):
        """
        Update the total cost, prompt tokens, and completion tokens.

        Args:
        prompt_tokens (int): The number of tokens used in the prompt.
        completion_tokens (int): The number of tokens used in the completion.
        model (str): The model used for the API call.
        """
        # the .model property in API responses can contain version suffixes like -v2
        from autogpt.llm.providers.openai import OPEN_AI_MODELS

        model = model[:-3] if model.endswith("-v2") else model
        model_info = OPEN_AI_MODELS[model]

        self.total_prompt_tokens += prompt_tokens
        self.total_completion_tokens += completion_tokens
        self.total_api_calls += 1
        self.total_cost += prompt_tokens * model_info.prompt_token_cost / 1000
        if issubclass(type(model_info), CompletionModelInfo):
            self.total_cost += (
                completion_tokens * model_info.completion_token_cost / 1000
            )

        self._write_tracker_files(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            model=model,
            source=source,
        )
        logger.debug(f"Total running cost: ${self.total_cost:.3f}")

    def set_total_budget(self, total_budget):
        """
        Sets the total user-defined budget for API calls.

        Args:
        total_budget (float): The total budget for API calls.
        """
        self.total_budget = total_budget

    def get_total_prompt_tokens(self):
        """
        Get the total number of prompt tokens.

        Returns:
        int: The total number of prompt tokens.
        """
        return self.total_prompt_tokens

    def get_total_completion_tokens(self):
        """
        Get the total number of completion tokens.

        Returns:
        int: The total number of completion tokens.
        """
        return self.total_completion_tokens

    def get_total_cost(self):
        """
        Get the total cost of API calls.

        Returns:
        float: The total cost of API calls.
        """
        return self.total_cost

    def get_total_budget(self):
        """
        Get the total user-defined budget for API calls.

        Returns:
        float: The total budget for API calls.
        """
        return self.total_budget

    def get_models(self, **openai_credentials) -> List[Model]:
        """
        Get list of available GPT models.

        Returns:
        list: List of available GPT models.

        """
        if self.models is None:
            all_models = openai.Model.list(**openai_credentials)["data"]
            self.models = [model for model in all_models if "gpt" in model["id"]]

        return self.models
