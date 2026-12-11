"use client";

import { useEffect, useState } from "react";
import { API_BASE_URL, api } from "@/services/api";
import type { DebugEvent, DebugSession } from "@/types";

export function useDebugSessionStream(sessionId: string) {
  const [session, setSession] = useState<DebugSession | null>(null);
  const [events, setEvents] = useState<DebugEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    let eventSource: EventSource | null = null;
    let pollTimer: ReturnType<typeof setInterval> | null = null;

    const refresh = async () => {
      try {
        const data = await api.getDebugSession(sessionId);
        if (!active) return;
        setSession(data);
        if (data.events && data.events.length > 0) {
          setEvents(data.events);
        }
        setLoading(false);
        if (
          data.status === "completed" ||
          data.status === "inconclusive" ||
          data.status === "failed"
        ) {
          if (pollTimer) clearInterval(pollTimer);
          eventSource?.close();
        }
      } catch (err) {
        if (!active) return;
        setError(err instanceof Error ? err.message : "Failed to load debug session");
        setLoading(false);
      }
    };

    refresh();

    try {
      eventSource = new EventSource(`${API_BASE_URL}/debug/sessions/${sessionId}/stream`);
      const eventNames = [
        "session_started",
        "query_understood",
        "investigation_planned",
        "agent_started",
        "agent_progress",
        "tool_executed",
        "agent_completed",
        "evidence_aggregated",
        "synthesis_started",
        "report_completed",
        "session_failed",
      ];
      for (const name of eventNames) {
        eventSource.addEventListener(name, (e) => {
          if (!active) return;
          try {
            const parsed = JSON.parse((e as MessageEvent).data) as DebugEvent;
            setEvents((prev) => {
              const dup = prev.some(
                (p) =>
                  p.event === parsed.event &&
                  p.timestamp === parsed.timestamp &&
                  p.message === parsed.message
              );
              return dup ? prev : [...prev, parsed];
            });
            if (name === "report_completed" || name === "session_failed") {
              refresh();
            }
          } catch {
            // ignore parse failure
          }
        });
      }
    } catch {
      // Fallback to polling if EventSource unavailable
    }

    pollTimer = setInterval(refresh, 2000);

    return () => {
      active = false;
      eventSource?.close();
      if (pollTimer) clearInterval(pollTimer);
    };
  }, [sessionId]);

  return { session, events, error, loading };
}
