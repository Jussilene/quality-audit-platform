"""Exemplo de envio para a QualivIA Integration API (Python 3 + requests)."""
import time
import requests

BASE = "https://SEU-DOMINIO/api/v1"
HEADERS = {"Authorization": "Bearer SUA_CHAVE"}

atendimento = {
    "external_id": "atendimento-123", "type": "chat",
    "employee_external_id": "func-10", "employee_name": "Carla",
    "started_at": "2026-11-22T09:00:00-03:00", "ended_at": "2026-11-22T09:15:00-03:00",
    "messages": [
        {"sender_type": "customer", "timestamp": "2026-11-22T09:00:00-03:00", "text": "Preciso de ajuda"},
        {"sender_type": "employee", "timestamp": "2026-11-22T09:00:18-03:00", "text": "Olá! Vou verificar."},
    ],
}
r = requests.post(f"{BASE}/ingestion/conversations", json=atendimento, headers=HEADERS, timeout=30)
r.raise_for_status()
job = r.json()["job"]
while job["status"] in ("na_fila", "processando"):
    time.sleep(3)
    job = requests.get(f"{BASE}/ingestion/jobs/{job['id']}", headers=HEADERS, timeout=30).json()["job"]
print("Situação:", job["status"], job.get("error") or "")
if job["status"] == "auditada":
    audit = requests.get(f"{BASE}/audits/{job['meeting_id']}", headers=HEADERS, timeout=30).json()["audit"]
    print("Nota:", audit["score"], "| Cobertura:", audit["coverage"], "%")
