import { describe, expect, it } from 'vitest';
import {
  addUserMessage,
  handleAgentTranscription,
  handleUserVoiceTranscription,
} from './transcript';
import type { TranscriptMessage } from './transcript';

describe('transcript helpers', () => {
  it('adds user chat messages cleanly', () => {
    const initial: TranscriptMessage[] = [];
    const updated = addUserMessage(initial, 'Doctor Sharma ke slots batayein');

    expect(updated).toHaveLength(1);
    expect(updated[0].sender).toBe('user');
    expect(updated[0].text).toBe('Doctor Sharma ke slots batayein');
    expect(updated[0].isFinal).toBe(true);
    expect(typeof updated[0].timestamp).toBe('number');
  });

  it('ignores empty user messages and whitespace-only strings', () => {
    const initial: TranscriptMessage[] = [];
    expect(addUserMessage(initial, '')).toHaveLength(0);
    expect(addUserMessage(initial, '   ')).toHaveLength(0);
    expect(addUserMessage(initial, '\n\t  ')).toHaveLength(0);
  });

  it('preserves existing messages when new user message is added', () => {
    const initial: TranscriptMessage[] = [
      {
        id: 'msg-1',
        sender: 'agent',
        text: 'नमस्ते! मैं आपकी क्या मदद कर सकती हूँ?',
        isFinal: true,
        timestamp: Date.now() - 5000,
      },
    ];

    const updated = addUserMessage(initial, 'Mujhe appointment book karni hai');
    expect(updated).toHaveLength(2);
    expect(updated[0].text).toBe('नमस्ते! मैं आपकी क्या मदद कर सकती हूँ?');
    expect(updated[1].text).toBe('Mujhe appointment book karni hai');
    expect(updated[1].sender).toBe('user');
  });

  it('updates an interim agent bubble across stream chunks then finalizes it', () => {
    const initial: TranscriptMessage[] = [];

    // First interim chunk
    const step1 = handleAgentTranscription(initial, 'नमस्ते', false, null);
    expect(step1.messages).toHaveLength(1);
    expect(step1.messages[0].text).toBe('नमस्ते');
    expect(step1.messages[0].isFinal).toBe(false);
    expect(step1.messages[0].sender).toBe('agent');
    expect(step1.interimId).toBeTruthy();

    const interimId = step1.interimId;

    // Second interim chunk (updates in place)
    const step2 = handleAgentTranscription(step1.messages, 'नमस्ते! मैं संवाद', false, interimId);
    expect(step2.messages).toHaveLength(1);
    expect(step2.messages[0].id).toBe(interimId);
    expect(step2.messages[0].text).toBe('नमस्ते! मैं संवाद');
    expect(step2.messages[0].isFinal).toBe(false);
    expect(step2.interimId).toBe(interimId);

    // Final chunk (finalizes and resets interimId to null)
    const step3 = handleAgentTranscription(
      step2.messages,
      'नमस्ते! मैं संवाद क्लीनिक की रिसेप्शनिस्ट हूँ।',
      true,
      interimId
    );
    expect(step3.messages).toHaveLength(1);
    expect(step3.messages[0].id).toBe(interimId);
    expect(step3.messages[0].text).toBe('नमस्ते! मैं संवाद क्लीनिक की रिसेप्शनिस्ट हूँ।');
    expect(step3.messages[0].isFinal).toBe(true);
    expect(step3.interimId).toBeNull();

    // Next utterance creates a brand new message
    const step4 = handleAgentTranscription(
      step3.messages,
      'मैं आपकी क्या मदद कर सकती हूँ?',
      false,
      step3.interimId
    );
    expect(step4.messages).toHaveLength(2);
    expect(step4.messages[1].text).toBe('मैं आपकी क्या मदद कर सकती हूँ?');
    expect(step4.messages[1].id).not.toBe(interimId);
  });

  it('ignores empty agent transcription text', () => {
    const initial: TranscriptMessage[] = [];
    const res = handleAgentTranscription(initial, '   ', false, null);
    expect(res.messages).toHaveLength(0);
    expect(res.interimId).toBeNull();
  });

  it('appends user voice STT transcription only when final', () => {
    const initial: TranscriptMessage[] = [];

    const nonFinal = handleUserVoiceTranscription(initial, 'Hello', false);
    expect(nonFinal).toHaveLength(0);

    const final = handleUserVoiceTranscription(initial, 'Clinic ki fees kya hai?', true);
    expect(final).toHaveLength(1);
    expect(final[0].sender).toBe('user');
    expect(final[0].text).toBe('Clinic ki fees kya hai?');
    expect(final[0].isFinal).toBe(true);
  });

  it('ignores empty or whitespace-only user voice STT', () => {
    const initial: TranscriptMessage[] = [];
    expect(handleUserVoiceTranscription(initial, '  ', true)).toHaveLength(0);
  });
});
