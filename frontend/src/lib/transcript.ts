export type MessageSender = 'user' | 'agent';

export interface TranscriptMessage {
  id: string;
  sender: MessageSender;
  text: string;
  isFinal: boolean;
  timestamp: number;
}

export interface AgentTranscriptionResult {
  messages: TranscriptMessage[];
  interimId: string | null;
}

let nextId = 1;
export function generateMessageId(prefix: string = 'msg'): string {
  return `${prefix}-${Date.now()}-${nextId++}-${Math.random().toString(36).slice(2, 7)}`;
}

/**
 * Appends a user-sent chat message to the transcript.
 */
export function addUserMessage(
  messages: readonly TranscriptMessage[],
  text: string
): TranscriptMessage[] {
  const trimmed = text.trim();
  if (!trimmed) {
    return [...messages];
  }

  const newMessage: TranscriptMessage = {
    id: generateMessageId('user'),
    sender: 'user',
    text: trimmed,
    isFinal: true,
    timestamp: Date.now(),
  };

  return [...messages, newMessage];
}

/**
 * Handles incoming agent transcription stream chunks (interim or final).
 * Updates the current interim bubble if active, or creates a new one.
 */
export function handleAgentTranscription(
  messages: readonly TranscriptMessage[],
  text: string,
  isFinal: boolean,
  currentInterimId: string | null
): AgentTranscriptionResult {
  const trimmed = text.trim();
  if (!trimmed) {
    return {
      messages: [...messages],
      interimId: currentInterimId,
    };
  }

  // If we have an existing interim bubble, find and update it
  if (currentInterimId) {
    const existingIndex = messages.findIndex((m) => m.id === currentInterimId);
    if (existingIndex !== -1) {
      const updatedMessages = [...messages];
      updatedMessages[existingIndex] = {
        ...updatedMessages[existingIndex],
        text: trimmed,
        isFinal,
      };

      return {
        messages: updatedMessages,
        interimId: isFinal ? null : currentInterimId,
      };
    }
  }

  // Otherwise, create a new agent bubble
  const newId = generateMessageId('agent');
  const newMessage: TranscriptMessage = {
    id: newId,
    sender: 'agent',
    text: trimmed,
    isFinal,
    timestamp: Date.now(),
  };

  return {
    messages: [...messages, newMessage],
    interimId: isFinal ? null : newId,
  };
}

/**
 * Handles incoming user voice transcription (STT).
 * Only final utterances are appended to avoid noisy partial audio transcripts.
 */
export function handleUserVoiceTranscription(
  messages: readonly TranscriptMessage[],
  text: string,
  isFinal: boolean
): TranscriptMessage[] {
  if (!isFinal) {
    return [...messages];
  }

  const trimmed = text.trim();
  if (!trimmed) {
    return [...messages];
  }

  const newMessage: TranscriptMessage = {
    id: generateMessageId('user-stt'),
    sender: 'user',
    text: trimmed,
    isFinal: true,
    timestamp: Date.now(),
  };

  return [...messages, newMessage];
}
