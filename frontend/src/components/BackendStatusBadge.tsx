"use client";

import { useEffect, useState } from "react";
import { CheckCircle2, AlertCircle, RefreshCw } from "lucide-react";
import { checkBackendHealth } from "@/lib/api";

const API_URL =
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:3001/api/v1";

export function BackendStatusBadge() {
  const [status, setStatus] = useState<"checking" | "online" | "mock">("checking");

  useEffect(() => {
    let vigente = true;
    checkBackendHealth().then((res) => {
      if (vigente) setStatus(res.online ? "online" : "mock");
    });
    return () => {
      vigente = false;
    };
  }, []);

  const reintentar = async () => {
    setStatus("checking");
    const res = await checkBackendHealth();
    setStatus(res.online ? "online" : "mock");
  };

  return (
    <div className="flex items-center gap-2">
      <div
        className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-medium border transition-colors ${
          status === "online"
            ? "bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-800"
            : status === "mock"
            ? "bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950/40 dark:text-amber-300 dark:border-amber-800"
            : "bg-slate-50 text-slate-600 border-slate-200 dark:bg-slate-900 dark:text-slate-400 dark:border-slate-800"
        }`}
        title={`URL API: ${API_URL}`}
      >
        {status === "checking" && <RefreshCw className="w-3.5 h-3.5 animate-spin text-slate-500" />}
        {status === "online" && <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />}
        {status === "mock" && <AlertCircle className="w-3.5 h-3.5 text-amber-600 dark:text-amber-400" />}

        <span>
          {status === "checking" && "Despertando servidor…"}
          {status === "online" && "API Backend Conectada"}
          {status === "mock" && "Modo Datos Mock (API Offline)"}
        </span>
      </div>

      <button
        onClick={() => void reintentar()}
        className="p-1 rounded text-slate-400 hover:text-slate-600 dark:hover:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
        title="Reintentar verificación de conexión"
      >
        <RefreshCw className="w-3 h-3" />
      </button>
    </div>
  );
}
