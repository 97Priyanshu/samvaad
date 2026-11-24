import { useCallback, useEffect, useRef, useState } from 'react';
import { Room, RoomEvent, Track } from 'livekit-client';
import {
  addUserMessage,
  handleAgentTranscription,
  handleUserVoiceTranscription,
} from './transcript';
import type { TranscriptMessage } from './transcript';
import { fetchLivekitToken } from './tokenService';

export type CallState = 'idle' | 'connecting' | 'connected' | 'ended' | 'error';
export type MicPermissionState = 'prompt' | 'granted' | 'denied';

export interface UseCallOptions {
  defaultMicEnabled?: boolean;
  defaultAudioPlaybackEnabled?: boolean;
}

export function useCall(options: UseCallOptions = {}) {
  const {
    defaultMicEnabled = true,
    defaultAudioPlaybackEnabled = true,
  } = options;

  const [callState, setCallState] = useState<CallState>('idle');
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [connectingNotice, setConnectingNotice] = useState<string | null>(null);
  const [micPermission, setMicPermission] = useState<MicPermissionState>('prompt');
  const [micError, setMicError] = useState<string | null>(null);
  const [isMicEnabled, setIsMicEnabled] = useState<boolean>(defaultMicEnabled);
  const [isAudioPlaybackEnabled, setIsAudioPlaybackEnabled] = useState<boolean>(defaultAudioPlaybackEnabled);
  const [roomName, setRoomName] = useState<string | null>(null);
  const [messages, setMessages] = useState<TranscriptMessage[]>([]);

  const roomRef = useRef<Room | null>(null);
  const audioElementsRef = useRef<Set<HTMLMediaElement>>(new Set());
  const currentInterimIdRef = useRef<string | null>(null);
  const isAudioPlaybackRef = useRef<boolean>(isAudioPlaybackEnabled);
  const tokenAbortControllerRef = useRef<AbortController | null>(null);

  // Keep ref in sync with state for callbacks
  useEffect(() => {
    isAudioPlaybackRef.current = isAudioPlaybackEnabled;
  }, [isAudioPlaybackEnabled]);

  const cleanupAudioElements = useCallback(() => {
    audioElementsRef.current.forEach((el) => {
      try {
        el.srcObject = null;
        el.remove();
      } catch (e) {
        console.warn('Error detaching audio element:', e);
      }
    });
    audioElementsRef.current.clear();
  }, []);

  const endCall = useCallback(async () => {
    setCallState('ended');
    setConnectingNotice(null);
    if (tokenAbortControllerRef.current) {
      tokenAbortControllerRef.current.abort();
      tokenAbortControllerRef.current = null;
    }
    const room = roomRef.current;
    roomRef.current = null;
    currentInterimIdRef.current = null;

    cleanupAudioElements();

    if (room) {
      try {
        await room.disconnect();
      } catch (err) {
        console.warn('Error during disconnect:', err);
      }
    }
  }, [cleanupAudioElements]);

  const startCall = useCallback(async (opts?: { requestMic?: boolean }) => {
    const shouldRequestMic = opts?.requestMic ?? isMicEnabled;

    setErrorMessage(null);
    setMicError(null);
    setConnectingNotice(null);
    setCallState('connecting');

    const abortController = new AbortController();
    tokenAbortControllerRef.current = abortController;

    try {
      // 1. Request room token from Django backend with wake-up timeout handling
      const { token, url, room: receivedRoomName } = await fetchLivekitToken({
        signal: abortController.signal,
        onSlow: (msg) => {
          setConnectingNotice(msg);
        },
      });

      tokenAbortControllerRef.current = null;
      setConnectingNotice(null);
      setRoomName(receivedRoomName || 'Samvaad Room');

      // 2. Instantiate LiveKit Room
      const room = new Room({
        adaptiveStream: true,
        dynacast: true,
        audioCaptureDefaults: {
          autoGainControl: true,
          echoCancellation: true,
          noiseSuppression: true,
        },
      });
      roomRef.current = room;

      // 3. Register live transcription text stream handler
      room.registerTextStreamHandler('lk.transcription', async (reader, participantInfo) => {
        try {
          const attrs = (reader.info.attributes || {}) as Record<string, string>;
          const isFinal = attrs['lk.transcription_final'] === 'true';
          const isAgent = participantInfo.identity !== room.localParticipant.identity;

          const text = await reader.readAll();
          if (!text || !text.trim()) return;

          if (isAgent) {
            setMessages((prev) => {
              const res = handleAgentTranscription(
                prev,
                text,
                isFinal,
                currentInterimIdRef.current
              );
              currentInterimIdRef.current = res.interimId;
              return res.messages;
            });
          } else {
            if (isFinal) {
              setMessages((prev) => handleUserVoiceTranscription(prev, text, true));
            }
          }
        } catch (readErr) {
          console.warn('Error reading transcription stream:', readErr);
        }
      });

      // 4. Register room event handlers
      room.on(RoomEvent.Connected, () => {
        setCallState('connected');
      });

      room.on(RoomEvent.TrackSubscribed, (track) => {
        if (track.kind === Track.Kind.Audio) {
          const el = track.attach();
          audioElementsRef.current.add(el);
          el.muted = !isAudioPlaybackRef.current;
        }
      });

      room.on(RoomEvent.TrackUnsubscribed, (track) => {
        if (track.kind === Track.Kind.Audio) {
          track.detach().forEach((el) => {
            audioElementsRef.current.delete(el as HTMLMediaElement);
            el.remove();
          });
        }
      });

      room.on(RoomEvent.Disconnected, () => {
        currentInterimIdRef.current = null;
        cleanupAudioElements();
        setCallState('ended');
      });

      // 5. Connect to LiveKit room
      await room.connect(url, token);

      // 6. Handle Microphone setup
      if (shouldRequestMic) {
        try {
          await room.localParticipant.setMicrophoneEnabled(true);
          setIsMicEnabled(true);
          setMicPermission('granted');
          setMicError(null);
        } catch (micErr: any) {
          console.warn('Microphone permission denied or device error:', micErr);
          setIsMicEnabled(false);
          setMicPermission('denied');
          setMicError('Microphone permission was denied. You can continue speaking by enabling mic permissions, or use the text box below.');
        }
      } else {
        setIsMicEnabled(false);
      }
    } catch (err: any) {
      tokenAbortControllerRef.current = null;
      setConnectingNotice(null);
      if (err?.message === 'Request was cancelled.') {
        return;
      }
      console.error('Call initialization failed:', err);
      setErrorMessage(err.message || 'Failed to connect to the call.');
      setCallState('error');
      if (roomRef.current) {
        try {
          await roomRef.current.disconnect();
        } catch {
          // ignore
        }
        roomRef.current = null;
      }
      cleanupAudioElements();
    }
  }, [cleanupAudioElements, isMicEnabled]);

  const toggleMicrophone = useCallback(async () => {
    const room = roomRef.current;
    if (!room || callState !== 'connected') {
      setIsMicEnabled((prev) => !prev);
      return;
    }

    const nextState = !room.localParticipant.isMicrophoneEnabled;
    try {
      await room.localParticipant.setMicrophoneEnabled(nextState);
      setIsMicEnabled(nextState);
      if (nextState) {
        setMicPermission('granted');
        setMicError(null);
      }
    } catch (err: any) {
      console.warn('Microphone permission error on toggle:', err);
      setIsMicEnabled(false);
      setMicPermission('denied');
      setMicError('Could not access microphone. Please check your browser microphone settings.');
    }
  }, [callState]);

  const toggleAudioPlayback = useCallback(() => {
    setIsAudioPlaybackEnabled((prev) => {
      const next = !prev;
      isAudioPlaybackRef.current = next;
      audioElementsRef.current.forEach((el) => {
        el.muted = !next;
      });
      return next;
    });
  }, []);

  const sendTextMessage = useCallback(
    async (text: string) => {
      const trimmed = text.trim();
      if (!trimmed) return;

      const room = roomRef.current;
      if (!room || callState !== 'connected') {
        throw new Error('Cannot send message while not connected to a call.');
      }

      await room.localParticipant.sendText(trimmed, { topic: 'lk.chat' });
      setMessages((prev) => addUserMessage(prev, trimmed));
    },
    [callState]
  );

  const clearMessages = useCallback(() => {
    setMessages([]);
    currentInterimIdRef.current = null;
  }, []);

  // Cleanup on unmount or tab close
  useEffect(() => {
    const handleBeforeUnload = () => {
      if (roomRef.current) {
        roomRef.current.disconnect();
      }
    };

    window.addEventListener('beforeunload', handleBeforeUnload);
    return () => {
      window.removeEventListener('beforeunload', handleBeforeUnload);
      if (roomRef.current) {
        roomRef.current.disconnect();
      }
      cleanupAudioElements();
    };
  }, [cleanupAudioElements]);

  return {
    callState,
    errorMessage,
    connectingNotice,
    micPermission,
    micError,
    isMicEnabled,
    isAudioPlaybackEnabled,
    roomName,
    messages,
    startCall,
    endCall,
    toggleMicrophone,
    toggleAudioPlayback,
    sendTextMessage,
    clearMessages,
  };
}
