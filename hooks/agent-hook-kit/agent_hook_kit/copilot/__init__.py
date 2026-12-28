"""GitHub Copilot."""

from .adapter import COPILOT as COPILOT
from .payloads import CopilotPayload as CopilotPayload
from .payloads import CopilotPostToolUse as CopilotPostToolUse
from .payloads import CopilotPreToolUse as CopilotPreToolUse
from .payloads import CopilotPrompt as CopilotPrompt
from .payloads import CopilotSessionEnd as CopilotSessionEnd
from .payloads import CopilotSessionStart as CopilotSessionStart
from .payloads import CopilotStop as CopilotStop
from .payloads import CopilotSubagentStart as CopilotSubagentStart
from .payloads import CopilotSubagentStop as CopilotSubagentStop
from .payloads import copilot_payload as copilot_payload
