import React, { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { useCall } from '../lib/useCall';
import type { TranscriptMessage } from '../lib/transcript';
import { pingHealth } from '../lib/tokenService';

export function TalkPage() {
  const {
    callState,
    errorMessage,
    connectingNotice,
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
  } = useCall();

  const [inputText, setInputText] = useState('');
  const [isSending, setIsSending] = useState(false);
  const transcriptBottomRef = useRef<HTMLDivElement>(null);
  const textInputRef = useRef<HTMLInputElement>(null);

  // Wake up sleeping Render backend silently when TalkPage loads
  useEffect(() => {
    pingHealth();
  }, []);

  // Auto-scroll transcript on new messages
  useEffect(() => {
    transcriptBottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  // Focus input when call connects
  useEffect(() => {
    if (callState === 'connected') {
      textInputRef.current?.focus();
    }
  }, [callState]);

  const handleStartCall = async () => {
    await startCall();
  };

  const handleEndCall = async () => {
    await endCall();
  };

  const handleSendMessage = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    const trimmed = inputText.trim();
    if (!trimmed || callState !== 'connected' || isSending) return;

    try {
      setIsSending(true);
      await sendTextMessage(trimmed);
      setInputText('');
    } catch (err) {
      console.error('Failed to send text:', err);
    } finally {
      setIsSending(false);
      textInputRef.current?.focus();
    }
  };

  const formatTime = (ts: number) => {
    return new Date(ts).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  };

  const getStatusBadge = () => {
    switch (callState) {
      case 'idle':
        return <span className="status-badge idle"><span className="dot" /> Idle</span>;
      case 'connecting':
        return <span className="status-badge connecting"><span className="dot pulse" /> Connecting...</span>;
      case 'connected':
        return <span className="status-badge connected"><span className="dot pulse" /> In Call</span>;
      case 'ended':
        return <span className="status-badge ended"><span className="dot" /> Call Ended</span>;
      case 'error':
        return <span className="status-badge error"><span className="dot" /> Error</span>;
    }
  };

  return (
    <div className="talk-page-wrapper">
      <div className="talk-card">
        {/* Header */}
        <header className="talk-header">
          <div className="brand-row">
            <div className="brand-logo" aria-hidden="true">🩺</div>
            <div>
              <h1 className="brand-title">संवाद / Samvaad</h1>
              <p className="brand-subtitle">AI Clinic Voice &amp; Chat Receptionist</p>
            </div>
          </div>
          <p className="brand-description">
            Speak or type in Hindi or Hinglish to book appointments, check doctor availability, clinic timings, and fees.
          </p>
        </header>

        {/* Status Bar */}
        <div className="status-bar">
          <div className="status-left">
            <span className="status-label">Status:</span>
            {getStatusBadge()}
          </div>
          {roomName && callState === 'connected' && (
            <div className="room-badge" title={roomName}>
              Room: <code>{roomName}</code>
            </div>
          )}
        </div>

        {/* Server Wake-up Notice */}
        {callState === 'connecting' && connectingNotice && (
          <div className="alert-banner alert-info" role="status">
            <span className="alert-icon">⏳</span>
            <div className="alert-content">
              {connectingNotice}
            </div>
          </div>
        )}

        {/* Error Alert */}
        {callState === 'error' && errorMessage && (
          <div className="alert-banner alert-error" role="alert">
            <span className="alert-icon">⚠️</span>
            <div className="alert-content">
              <strong>Connection Error:</strong> {errorMessage}
            </div>
          </div>
        )}

        {/* Microphone Permission Warning */}
        {micError && (
          <div className="alert-banner alert-warning" role="alert">
            <span className="alert-icon">🎙️</span>
            <div className="alert-content">
              <strong>Microphone Notice:</strong> {micError}
            </div>
          </div>
        )}

        {/* Call Controls & Action Row */}
        <div className="controls-section">
          {callState !== 'connected' ? (
            <div className="action-buttons-container">
              <button
                type="button"
                className="btn btn-primary btn-large"
                onClick={handleStartCall}
                disabled={callState === 'connecting'}
                aria-label="Start Call"
              >
                {callState === 'connecting' ? (
                  <>
                    <span className="spinner" /> {connectingNotice || 'Connecting to Samvaad...'}
                  </>
                ) : (
                  <>
                    <svg className="btn-icon" width="20" height="20" fill="currentColor" viewBox="0 0 24 24">
                      <path d="M6.62 10.79a15.053 15.053 0 006.59 6.59l2.2-2.2c.27-.27.67-.36 1.02-.24 1.12.37 2.33.57 3.57.57.55 0 1 .45 1 1V20c0 .55-.45 1-1 1-9.39 0-17-7.61-17-17 0-.55.45-1 1-1h3.5c.55 0 1 .45 1 1 0 1.25.2 2.45.57 3.57.11.35.03.74-.25 1.02l-2.2 2.2z" />
                    </svg>
                    Start Call / कॉल शुरू करें
                  </>
                )}
              </button>
            </div>
          ) : (
            <div className="active-controls">
              <button
                type="button"
                className="btn btn-danger btn-large"
                onClick={handleEndCall}
                aria-label="End Call"
              >
                <svg className="btn-icon" width="20" height="20" fill="currentColor" viewBox="0 0 24 24">
                  <path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm5 11H7v-2h10v2z" />
                </svg>
                End Call / समाप्त करें
              </button>

              <div className="in-call-toggles">
                <button
                  type="button"
                  className={`btn btn-toggle ${isMicEnabled ? 'active' : 'muted'}`}
                  onClick={toggleMicrophone}
                  title={isMicEnabled ? 'Mute Microphone' : 'Unmute Microphone'}
                >
                  {isMicEnabled ? '🎤 Mic On' : '🔇 Mic Off'}
                </button>

                <button
                  type="button"
                  className={`btn btn-toggle ${isAudioPlaybackEnabled ? 'active' : 'muted'}`}
                  onClick={toggleAudioPlayback}
                  title={isAudioPlaybackEnabled ? 'Mute Speaker Audio' : 'Unmute Speaker Audio'}
                >
                  {isAudioPlaybackEnabled ? '🔊 Audio On' : '🔈 Audio Off'}
                </button>
              </div>
            </div>
          )}
        </div>

        {/* Live Transcript Area */}
        <section className="transcript-section" aria-label="Conversation Transcript">
          <div className="transcript-header">
            <span className="transcript-title">
              Live Transcript {messages.length > 0 && `(${messages.length})`}
            </span>
            {messages.length > 0 && (
              <button
                type="button"
                className="btn-clear"
                onClick={clearMessages}
                aria-label="Clear transcript"
              >
                Clear
              </button>
            )}
          </div>

          <div className="transcript-box">
            {messages.length === 0 ? (
              <div className="transcript-placeholder">
                {callState === 'connected' ? (
                  <p>
                    Connected! Speak into your microphone or type a question below.
                    <br />
                    <em>(Try: &ldquo;Clinic ki timings kya hain?&rdquo; or &ldquo;Doctor Sharma ke slots batayein&rdquo;)</em>
                  </p>
                ) : (
                  <p>Click &ldquo;Start Call&rdquo; above to talk or chat with Samvaad.</p>
                )}
              </div>
            ) : (
              <div className="messages-list">
                {messages.map((msg: TranscriptMessage) => (
                  <div
                    key={msg.id}
                    className={`message-bubble ${msg.sender === 'user' ? 'bubble-user' : 'bubble-agent'}`}
                  >
                    <div className="bubble-meta">
                      <span className="bubble-author">
                        {msg.sender === 'user' ? 'You / आप' : 'Samvaad / संवाद'}
                      </span>
                      <span className="bubble-time">{formatTime(msg.timestamp)}</span>
                    </div>
                    <div className={`bubble-content ${!msg.isFinal ? 'bubble-interim' : ''}`}>
                      {msg.text}
                      {!msg.isFinal && <span className="typing-dots">...</span>}
                    </div>
                  </div>
                ))}
                <div ref={transcriptBottomRef} />
              </div>
            )}
          </div>
        </section>

        {/* Optional Typed Text Input Row */}
        <form className="chat-input-form" onSubmit={handleSendMessage}>
          <input
            ref={textInputRef}
            type="text"
            className="chat-input"
            value={inputText}
            onChange={(e) => setInputText(e.target.value)}
            placeholder={
              callState === 'connected'
                ? 'Type in Hindi or Hinglish (e.g. Appointment book karni hai)...'
                : 'Connect to a call to send typed messages...'
            }
            disabled={callState !== 'connected' || isSending}
          />
          <button
            type="submit"
            className="btn btn-send"
            disabled={callState !== 'connected' || !inputText.trim() || isSending}
            aria-label="Send message"
          >
            {isSending ? (
              <span className="spinner-small" />
            ) : (
              <svg width="18" height="18" fill="currentColor" viewBox="0 0 24 24">
                <path d="M2.01 21L23 12 2.01 3 2 10l15 2-15 2z" />
              </svg>
            )}
            <span className="send-text">Send</span>
          </button>
        </form>

        <div className="talk-card-footer">
          <Link to="/staff/calls" className="btn-staff-link">
            Clinic Staff Area →
          </Link>
        </div>
      </div>
    </div>
  );
}
