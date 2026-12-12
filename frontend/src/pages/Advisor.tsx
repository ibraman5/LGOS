import { useEffect, useRef, useState } from "react";
import { Bot, Database, Plus, Send, Trash2 } from "lucide-react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { api } from "../api";
import { useI18n } from "../i18n";
import { Badge, Card, ErrorNote, Loader, Modal, PageHeader, useAction, useApi } from "../ui";

type Msg = { role: string; content: string; sources?: any[]; tools_used?: string[] };

const EXAMPLES_AR = ["ما الإدارات التي تعاني من ضعف الأداء؟", "ماذا يحدث إذا دمجنا وزارة النقل مع وزارة الأشغال؟",
  "ما أثر تخفيض ميزانية البنية التحتية بنسبة 10%؟", "ما الأحياء الأكثر احتياجاً للمشاريع؟", "هل من الأفضل تحويل إدارة النظافة إلى شركة؟"];
const EXAMPLES_EN = ["Which bodies are underperforming?", "What happens if we merge Transport with Public Works?",
  "What is the effect of a 10% cut to the infrastructure budget?", "Which districts most need projects?", "Should street cleaning become a company?"];

export default function Advisor() {
  const { t, locale, fmtDate } = useI18n();
  const status = useApi<any>("/api/advisor/status");
  const convs = useApi<any[]>("/api/advisor/conversations");
  const [conv, setConv] = useState<number | null>(null);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [text, setText] = useState("");
  const [deleteId, setDeleteId] = useState<number | null>(null);
  const a = useAction();
  const deleteAction = useAction();
  const end = useRef<HTMLDivElement>(null);
  useEffect(() =>  { end.current?.scrollIntoView({ behavior: "smooth" }); }, [msgs, a.busy]);
  const open = (id: number) => a.run(async () => {
    const c = await api(`/api/advisor/conversations/${id}`);
    setConv(id);
    setMsgs(c.messages);
  });
  const deleteConversation = () => {
    const id = deleteId;
    if (id === null) return;
    void deleteAction.run(async () => {
      await api(`/api/advisor/conversations/${id}`, { method: "DELETE" });
      if (conv === id) {
        setConv(null);
        setMsgs([]);
      }
      setDeleteId(null);
      await convs.reload();
    });
  };
  const send = (q?: string) => {
    const message = (q ?? text).trim();
    if (message.length < 2) return;
    setText("");
    setMsgs((m) => [...m, { role: "user", content: message }]);
    a.run(async () => {
      const r = await api("/api/advisor/chat", { body: { message, conversation_id: conv } });
      setConv(r.conversation_id);
      setMsgs((m) => [...m, { role: "assistant", content: r.answer, sources: r.sources, tools_used: r.tools_used }]);
      convs.reload();
    });
  };
  const examples = locale === "ar" ? EXAMPLES_AR : EXAMPLES_EN;
  return (
    <>
      <PageHeader title={<><Bot size={20} /> {t("adv_title")}</>} sub={t("adv_disclaimer")}
        actions={status.data?.configured && <Badge tone="ok">{status.data.provider} · {status.data.model}</Badge>} />
      <Loader state={status}>
        {status.data && !status.data.configured && <div className="notice warn">{t("adv_not_configured")}</div>}
        <div className="grid" style={{ gridTemplateColumns: "minmax(220px, 280px) minmax(0, 1fr)" }}>
          <Card>
            <button className="btn" style={{ width: "100%", justifyContent: "center" }} onClick={() => { setConv(null); setMsgs([]); }}><Plus size={15} />{t("new_chat")}</button>
            <div className="list" style={{ marginTop: 8 }}>{(convs.data ?? []).map((c) => (
              <div key={c.id} className="advisor-session">
                <button className="btn ghost advisor-session-open" aria-current={conv === c.id ? "true" : undefined}
                        style={{ background: conv === c.id ? "var(--brand-soft)" : undefined }}
                        onClick={() => open(c.id)}><span className="advisor-session-title">{c.title}<div className="small faint">{fmtDate(c.created_at)}</div></span></button>
                <button className="btn ghost sm advisor-session-delete" aria-label={`${t("delete_chat")}: ${c.title}`}
                        title={t("delete_chat")} disabled={deleteAction.busy || (conv === c.id && a.busy)}
                        onClick={() => { deleteAction.setError(null); setDeleteId(c.id); }}><Trash2 size={15} /></button>
              </div>))}</div>
            <ErrorNote error={convs.error} />
            {status.data?.tools && <details style={{ marginTop: 12 }}><summary className="small muted">{t("tools_used")} ({status.data.tools.length})</summary>
              <div className="small" style={{ marginTop: 6 }}>{status.data.tools.map((x: any) => <div key={x.name}><Database size={12} /> {x.name}{x.writes_draft && " ✎"}</div>)}</div></details>}
          </Card>
          <Card>
            <div className="chat">
              <div className="msgs">
                {!msgs.length && <div className="stack" style={{ padding: 10 }}>
                  {examples.map((q) => <button key={q} className="btn" style={{ justifyContent: "flex-start", whiteSpace: "normal" }} disabled={!status.data?.configured || a.busy} onClick={() => send(q)}>{q}</button>)}</div>}
                {msgs.map((m, i) => (
                  <div key={i} className={`msg ${m.role}`}>
                    {m.role === "assistant"
                      ? <div className="msg-markdown"><ReactMarkdown remarkPlugins={[remarkGfm]}>{m.content}</ReactMarkdown></div>
                      : m.content}
                    {(m.tools_used?.length || m.sources?.length) ? <div className="row small faint" style={{ marginTop: 8 }}>
                      {m.tools_used?.length ? <span>{t("tools_used")}: {[...new Set(m.tools_used)].join(", ")}</span> : null}
                      {m.sources?.length ? <details><summary>{t("sources")} ({m.sources.length})</summary><pre className="json">{JSON.stringify(m.sources, null, 1)}</pre></details> : null}
                    </div> : null}
                  </div>))}
                {a.busy && <div className="msg assistant faint">{t("thinking")}</div>}
                <ErrorNote error={a.error} />
                <div ref={end} />
              </div>
              <form className="chat-input" onSubmit={(e) => { e.preventDefault(); send(); }}>
                <textarea value={text} onChange={(e) => setText(e.target.value)} placeholder={t("adv_placeholder")} rows={2} style={{ minHeight: 48 }}
                          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }} disabled={!status.data?.configured} />
                <button className="btn primary" disabled={a.busy || !status.data?.configured}><Send size={16} />{t("send")}</button>
              </form>
            </div>
          </Card>
        </div>
      </Loader>
      {deleteId !== null && <Modal title={t("delete_chat")} onClose={() => { if (!deleteAction.busy) setDeleteId(null); }}
        footer={<>
          <button className="btn" disabled={deleteAction.busy} onClick={() => setDeleteId(null)}>{t("cancel")}</button>
          <button className="btn danger" disabled={deleteAction.busy} onClick={deleteConversation}>
            <Trash2 size={15} />{deleteAction.busy ? t("deleting") : t("delete")}
          </button>
        </>}>
        <p>{t("delete_chat_confirm")}</p>
        <ErrorNote error={deleteAction.error} />
      </Modal>}
    </>
  );
}
