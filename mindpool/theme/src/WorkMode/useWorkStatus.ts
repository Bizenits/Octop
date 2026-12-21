/** Poll the work instance's enrollment and connection status. */
import { useCallback, useEffect, useRef, useState } from "react";
import { workApi, type ClientStatus } from "../mindpool/api";

const POLL_MS = 5_000;

export function useWorkStatus(): {
  status: ClientStatus | null;
  error: string | null;
  reload: () => Promise<void>;
} {
  const [status, setStatus] = useState<ClientStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const alive = useRef(true);

  const reload = useCallback(async () => {
    try {
      const s = await workApi.status();
      if (alive.current) {
        setStatus(s);
        setError(null);
      }
    } catch (err) {
      if (alive.current) setError(err instanceof Error ? err.message : String(err));
    }
  }, []);

  useEffect(() => {
    alive.current = true;
    void reload();
    const timer = window.setInterval(() => void reload(), POLL_MS);
    return () => {
      alive.current = false;
      window.clearInterval(timer);
    };
  }, [reload]);

  return { status, error, reload };
}

/** A new AI turn can only start while enrolled and connected. */
export function canStartTurn(s: ClientStatus | null): boolean {
  return s?.status === "enrolled";
}
