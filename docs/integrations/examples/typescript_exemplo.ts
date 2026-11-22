// Exemplo de envio para a QualivIA Integration API (Node 18+ / TypeScript, fetch nativo).
const BASE = "https://SEU-DOMINIO/api/v1";
const headers = { Authorization: "Bearer SUA_CHAVE", "Content-Type": "application/json" };

type Job = { id: string; status: string; meeting_id: string | null; error: string | null };

async function enviarAtendimento(): Promise<void> {
  const body = {
    external_id: "atendimento-123", type: "chat", employee_external_id: "func-10", employee_name: "Carla",
    started_at: "2026-11-22T09:00:00-03:00",
    messages: [
      { sender_type: "customer", timestamp: "2026-11-22T09:00:00-03:00", text: "Preciso de ajuda" },
      { sender_type: "employee", timestamp: "2026-11-22T09:00:18-03:00", text: "Olá! Vou verificar." },
    ],
  };
  const res = await fetch(`${BASE}/ingestion/conversations`, { method: "POST", headers, body: JSON.stringify(body) });
  if (!res.ok) throw new Error((await res.json()).error?.message);
  let job: Job = (await res.json()).job;
  while (job.status === "na_fila" || job.status === "processando") {
    await new Promise((r) => setTimeout(r, 3000));
    job = (await (await fetch(`${BASE}/ingestion/jobs/${job.id}`, { headers })).json()).job;
  }
  console.log("Situação:", job.status, job.error ?? "");
}
enviarAtendimento().catch(console.error);
