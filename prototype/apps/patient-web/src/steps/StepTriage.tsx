import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { useApp } from "../context/AppContext";
import {
  chatReply,
  greetingMessage,
  mergeSymptoms,
  newMessageId,
  normalizeSymptom,
  SYMPTOM_CHIPS,
  type ChatMessage,
} from "../lib/triageChat";

type ConvMessage = { role: "user" | "assistant"; content: string };

function toConvMessages(msgs: ChatMessage[]): ConvMessage[] {
  return msgs
    .filter((m) => m.role === "user" || m.role === "assistant")
    .map((m) => ({ role: m.role as "user" | "assistant", content: m.text }));
}

export function StepTriage() {
  const { token, setStep, updateJourney, setError, clearError, error } = useApp();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [symptoms, setSymptoms] = useState<string[]>([]);
  const [input, setInput] = useState("");
  const [result, setResult] = useState<Record<string, unknown> | null>(null);
  const [busy, setBusy] = useState(false);
  const [chatBusy, setChatBusy] = useState(false);
  const [streamingText, setStreamingText] = useState("");
  const [readyToAssess, setReadyToAssess] = useState(false);
  const [aiMode, setAiMode] = useState<"ai" | "rules_fallback" | "unknown">("unknown");
  const abortRef = useRef<AbortController | null>(null);
  const chatEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    api
      .triageGreeting()
      .then((g) => setMessages([{ id: newMessageId(), role: "assistant", text: g.message }]))
      .catch(() =>
        setMessages([{ id: newMessageId(), role: "assistant", text: greetingMessage() }])
      );
    api
      .triageInfo()
      .then((info) => setAiMode(info.mode === "ai" ? "ai" : "rules_fallback"))
      .catch(() => setAiMode("unknown"));
  }, []);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, chatBusy, streamingText]);

  useEffect(() => () => { abortRef.current?.abort(); }, []);

  function sendTurn(userText: string) {
    if (!token || !userText.trim() || chatBusy) return;
    clearError();
    const text = userText.trim();

    const nextSymptoms = mergeSymptoms(symptoms, [normalizeSymptom(text)]);
    setSymptoms(nextSymptoms);

    const history: ConvMessage[] = toConvMessages(messages);

    setMessages((prev) => [...prev, { id: newMessageId(), role: "user", text }]);
    setChatBusy(true);
    setStreamingText("");

    let accumulated = "";
    let gotAnyDelta = false;
    const useRulesFallback = aiMode === "rules_fallback";

    const ctrl = api.triageChatStream(
      token,
      { message: text, history, symptoms: nextSymptoms },
      (delta) => {
        gotAnyDelta = true;
        accumulated += delta;
        setStreamingText(accumulated.replace("[READY_TO_ASSESS]", "").trimEnd());
      },
      () => {
        const clean = accumulated.replace("[READY_TO_ASSESS]", "").trim();
        setStreamingText("");
        if (clean) {
          setMessages((prev) => [
            ...prev,
            { id: newMessageId(), role: "assistant", text: clean },
          ]);
        }
        setChatBusy(false);
      },
      (errMsg) => {
        setStreamingText("");
        if (!gotAnyDelta && useRulesFallback) {
          const fallback = chatReply(nextSymptoms, text);
          setMessages((prev) => [
            ...prev,
            { id: newMessageId(), role: "assistant", text: fallback },
          ]);
        } else if (accumulated) {
          const clean = accumulated.replace("[READY_TO_ASSESS]", "").trim();
          if (clean) {
            setMessages((prev) => [...prev, { id: newMessageId(), role: "assistant", text: clean }]);
          }
        } else if (!errMsg.includes("AbortError")) {
          setError(
            errMsg ||
              "Could not reach the AI triage nurse. Restart services after setting ANTHROPIC_API_KEY."
          );
        }
        setChatBusy(false);
      },
      () => setReadyToAssess(true)
    );
    abortRef.current = ctrl;
  }

  function onChipClick(label: string) {
    if (symptoms.map((s) => s.toLowerCase()).includes(label.toLowerCase())) return;
    sendTurn(label);
  }

  function onSubmitInput(e: React.FormEvent) {
    e.preventDefault();
    if (!input.trim()) return;
    const text = input;
    setInput("");
    sendTurn(text);
  }

  async function completeIntake() {
    if (!token || chatBusy) return;
    clearError();
    setBusy(true);

    try {
      const res = await api.triage(token, symptoms);
      setResult(res);
      updateJourney({ triageSpecialty: String(res.recommendedSpecialty ?? "General Practice") });

      const msgs: { id: string; role: "user" | "assistant"; text: string }[] = [
        { id: newMessageId(), role: "user", text: "I'm ready — please complete my intake." },
      ];
      const report = res.clinicalReport?.trim();
      if (report) {
        msgs.push({
          id: newMessageId(),
          role: "assistant",
          text: "I've prepared your intake summary for your doctor:\n\n" + report,
        });
      } else if (res.explanation) {
        msgs.push({ id: newMessageId(), role: "assistant", text: res.explanation });
      }
      msgs.push({
        id: newMessageId(),
        role: "assistant",
        text: `Based on your intake, I recommend a ${res.recommendedSpecialty} consultation. ${res.recommendedAction}.`,
      });
      msgs.push({
        id: newMessageId(),
        role: "assistant",
        text: "This is advisory only — not a medical diagnosis. Your doctor will review everything during your teleconsultation.",
      });
      setMessages((prev) => [...prev, ...msgs]);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Assessment failed");
    } finally {
      setBusy(false);
    }
  }

  const hasSymptoms = symptoms.length > 0;
  const canComplete = !result && hasSymptoms && !chatBusy && !busy;

  return (
    <section className="card triage-card">
      <h2>AI symptom checker</h2>
      <p className="sub">
        Our AI intake nurse will ask follow-up questions based on your symptoms — medications,
        history, severity, and more. Everything goes to your doctor before your consultation.
      </p>
      {aiMode === "rules_fallback" && (
        <div className="alert">
          AI nurse is in demo mode — set ANTHROPIC_API_KEY in deploy/.env and restart services for
          dynamic conversation.
        </div>
      )}
      {error && <div className="alert">{error}</div>}

      <div className="chat-panel" aria-live="polite">
        {messages.map((m) => (
          <div key={m.id} className={`chat-bubble chat-${m.role}`}>
            {m.role === "assistant" && <span className="chat-avatar">AI</span>}
            <p>{m.text}</p>
          </div>
        ))}

        {chatBusy && (
          <div className="chat-bubble chat-assistant">
            <span className="chat-avatar">AI</span>
            {streamingText ? (
              <p>
                {streamingText}
                <span className="streaming-cursor">▍</span>
              </p>
            ) : (
              <p className="chat-typing-dots">
                <span className="typing-dot" />
                <span className="typing-dot" />
                <span className="typing-dot" />
              </p>
            )}
          </div>
        )}
        <div ref={chatEndRef} />
      </div>

      {!result && (
        <>
          <p className="chip-label">Quick symptom labels (optional — or type freely below)</p>
          <div className="chip-row">
            {SYMPTOM_CHIPS.map((s) => (
              <button
                key={s}
                type="button"
                className={`chip ${symptoms.map((x) => x.toLowerCase()).includes(s) ? "selected" : ""}`}
                onClick={() => onChipClick(s)}
                disabled={chatBusy || !!result}
              >
                {s}
              </button>
            ))}
          </div>

          <form className="chat-compose" onSubmit={onSubmitInput}>
            <input
              type="text"
              placeholder="Answer the nurse's question or describe how you feel…"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              disabled={chatBusy || busy}
              aria-label="Symptom message"
            />
            <button type="submit" className="btn btn-send" disabled={chatBusy || !input.trim()}>
              Send
            </button>
          </form>

          {readyToAssess && (
            <p className="sub" style={{ marginBottom: "0.25rem", color: "var(--primary)" }}>
              The nurse has enough information — you can complete your intake now.
            </p>
          )}

          <button
            type="button"
            className="btn btn-primary"
            disabled={!canComplete}
            onClick={completeIntake}
          >
            {busy ? "Processing…" : "Complete intake"}
          </button>
        </>
      )}

      {result && (
        <button type="button" className="btn btn-primary" onClick={() => setStep("booking")}>
          Book {String(result.recommendedSpecialty)}
        </button>
      )}
    </section>
  );
}
