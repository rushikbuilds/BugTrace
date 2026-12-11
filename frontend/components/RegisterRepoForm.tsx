"use client";

import React, { useState } from "react";
import { FolderPlus, Globe, HardDrive } from "lucide-react";
import { api } from "@/services/api";
import type { Repository } from "@/types";

export function RegisterRepoForm({ onRegistered }: { onRegistered: (repo: Repository) => void }) {
  const [sourceType, setSourceType] = useState<"local" | "remote">("local");
  const [name, setName] = useState("");
  const [localPath, setLocalPath] = useState("");
  const [url, setUrl] = useState("");
  const [autoIndex, setAutoIndex] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const repo = await api.registerRepository({
        name: name.trim() || undefined,
        source_type: sourceType,
        local_path: sourceType === "local" ? localPath.trim() : undefined,
        url: sourceType === "remote" ? url.trim() : undefined,
        auto_index: autoIndex,
      });
      setName("");
      setLocalPath("");
      setUrl("");
      onRegistered(repo);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to register repository");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <form
      onSubmit={handleSubmit}
      className="rounded-xl border border-slate-800 bg-surface-900 p-5 space-y-4"
    >
      <div className="flex items-center justify-between">
        <h2 className="flex items-center gap-2 text-base font-semibold text-white">
          <FolderPlus className="h-5 w-5 text-cyan-400" />
          Register Repository
        </h2>
        <div className="flex rounded-lg border border-slate-700 bg-surface-950 p-0.5 text-xs">
          <button
            type="button"
            onClick={() => setSourceType("local")}
            className={`flex items-center gap-1.5 rounded-md px-3 py-1 font-medium transition ${
              sourceType === "local" ? "bg-cyan-600 text-white" : "text-slate-400 hover:text-white"
            }`}
          >
            <HardDrive className="h-3.5 w-3.5" />
            Local Path
          </button>
          <button
            type="button"
            onClick={() => setSourceType("remote")}
            className={`flex items-center gap-1.5 rounded-md px-3 py-1 font-medium transition ${
              sourceType === "remote" ? "bg-cyan-600 text-white" : "text-slate-400 hover:text-white"
            }`}
          >
            <Globe className="h-3.5 w-3.5" />
            GitHub URL
          </button>
        </div>
      </div>

      <div className="grid gap-3 md:grid-cols-3">
        <div>
          <label className="mb-1 block text-xs font-medium text-slate-400">
            Display Name (optional)
          </label>
          <input
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="e.g. payments-service"
            className="w-full rounded-lg border border-slate-700 bg-surface-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-cyan-500 focus:outline-none"
          />
        </div>

        <div className="md:col-span-2">
          {sourceType === "local" ? (
            <>
              <label className="mb-1 block text-xs font-medium text-slate-400">
                Local Repository Directory
              </label>
              <input
                type="text"
                required
                value={localPath}
                onChange={(e) => setLocalPath(e.target.value)}
                placeholder="C:\path\to\repository or /workspace/repo"
                className="w-full rounded-lg border border-slate-700 bg-surface-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-cyan-500 focus:outline-none"
              />
            </>
          ) : (
            <>
              <label className="mb-1 block text-xs font-medium text-slate-400">
                GitHub Repository URL
              </label>
              <input
                type="url"
                required
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                placeholder="https://github.com/owner/repository"
                className="w-full rounded-lg border border-slate-700 bg-surface-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-cyan-500 focus:outline-none"
              />
            </>
          )}
        </div>
      </div>

      {error && <p className="text-sm text-rose-400">{error}</p>}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <label className="flex items-center gap-2 text-xs text-slate-300">
          <input
            type="checkbox"
            checked={autoIndex}
            onChange={(e) => setAutoIndex(e.target.checked)}
            className="rounded border-slate-600 bg-surface-950 text-cyan-500"
          />
          Start AST & vector indexing immediately
        </label>
        <button
          type="submit"
          disabled={submitting}
          className="rounded-lg bg-cyan-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-cyan-500 disabled:opacity-50"
        >
          {submitting ? "Registering..." : "Register Repository"}
        </button>
      </div>
    </form>
  );
}
