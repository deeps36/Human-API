import { useEffect, useState } from "react";

const API_URL = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

type Health = "checking" | "ok" | "unreachable";

export default function App() {
  const [health, setHealth] = useState<Health>("checking");

  useEffect(() => {
    fetch(`${API_URL}/health`)
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((body: { status: string }) => setHealth(body.status === "ok" ? "ok" : "unreachable"))
      .catch(() => setHealth("unreachable"));
  }, []);

  return (
    <main style={{ fontFamily: "system-ui, sans-serif", maxWidth: 640, margin: "48px auto" }}>
      <h1>Human API</h1>
      <p>Turns vague issue reports into complete, approved tickets.</p>
      <p>
        Backend: <strong data-testid="health">{health}</strong>
      </p>
    </main>
  );
}
