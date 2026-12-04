use crate::error::Error;
use serde::{Deserialize, Serialize};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Role {
    System,
    User,
    Assistant,
    Tool,
}
impl Role {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::System => "system",
            Self::User => "user",
            Self::Assistant => "assistant",
            Self::Tool => "tool",
        }
    }
    pub fn parse(s: &str) -> Result<Self, Error> {
        match s {
            "system" => Ok(Self::System),
            "user" => Ok(Self::User),
            "assistant" => Ok(Self::Assistant),
            "tool" => Ok(Self::Tool),
            _ => Err(Error::InvalidEntry(
                "role must be system, user, assistant or tool",
            )),
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Kind {
    /// An ordinary conversation message.
    Message,
    /// An assistant request to run a tool. Pairs with the `ToolResult` that has the same id.
    ToolCall,
    /// Output of a tool. Large and usually stale soon: the first thing the engine clears.
    ToolResult,
    /// Retrieved or attached material (RAG chunk, file). Untrusted by default.
    Document,
    /// Produced by `compact`; stands in for the entries it covers.
    Summary,
}
impl Kind {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Message => "message",
            Self::ToolCall => "tool_call",
            Self::ToolResult => "tool_result",
            Self::Document => "document",
            Self::Summary => "summary",
        }
    }
    pub fn parse(s: &str) -> Result<Self, Error> {
        match s {
            "message" => Ok(Self::Message),
            "tool_call" => Ok(Self::ToolCall),
            "tool_result" => Ok(Self::ToolResult),
            "document" => Ok(Self::Document),
            _ => Err(Error::InvalidEntry(
                "kind must be message, tool_call, tool_result or document",
            )),
        }
    }
}

/// Where the content came from, not how good it is. Untrusted content is wrapped in the view
/// and can never be a system instruction or be pinned.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Trust {
    Trusted,
    Untrusted,
}
impl Trust {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Trusted => "trusted",
            Self::Untrusted => "untrusted",
        }
    }
    pub fn parse(s: &str) -> Result<Self, Error> {
        match s {
            "trusted" => Ok(Self::Trusted),
            "untrusted" => Ok(Self::Untrusted),
            _ => Err(Error::InvalidEntry("trust must be trusted or untrusted")),
        }
    }
}
