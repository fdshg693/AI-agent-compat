"""Typed, agent-independent hooks for AI coding agents. See README.md."""

from .agent import Agent as Agent
from .events import AfterTool as AfterTool
from .events import AgentName as AgentName
from .events import BeforeTool as BeforeTool
from .events import Event as Event
from .events import NativeEvent as NativeEvent
from .events import PathOperation as PathOperation
from .events import PromptSubmit as PromptSubmit
from .events import SessionEnd as SessionEnd
from .events import SessionStart as SessionStart
from .events import Stop as Stop
from .events import SubagentState as SubagentState
from .events import ToolEvent as ToolEvent
from .events import ToolKind as ToolKind
from .events import ToolOutcome as ToolOutcome
from .events import TouchedPath as TouchedPath
from .hook import Hook as Hook
from .hook import OnError as OnError
from .responses import AddContext as AddContext
from .responses import Ask as Ask
from .responses import BeforeToolResponse as BeforeToolResponse
from .responses import Continue as Continue
from .responses import Deny as Deny
from .responses import NativeOutput as NativeOutput
from .responses import PromptSubmitResponse as PromptSubmitResponse
from .runtime import run_hook as run_hook
