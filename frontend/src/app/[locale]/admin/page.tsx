"use client";

import { Activity, CheckCircle2, Clock, Download, MessageSquarePlus, RefreshCw, RotateCcw, Save, Shield, SlidersHorizontal, Trash2, Users } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useRouter } from "next/navigation";
import React, { useCallback, useEffect, useState } from "react";

import { AdminTicketManager } from "@/components/feedback/AdminTicketManager";
import { FeedbackEmailCard } from "@/components/feedback/FeedbackEmailCard";
import { AppShell } from "@/components/layout/AppShell";
import { useAuth } from "@/context/AuthContext";
import { ApiError, apiRequest, auditLogDownloadUrl } from "@/lib/api";
import type {
  AuditLogQueryResponse,
  FeedbackConfigResponse,
  RuntimeSettingsResponse,
  RuntimeSettingsValues,
  SystemStatusResponse,
  UserProfile,
  UserRole,
} from "@/lib/types";

type SettingKey = keyof RuntimeSettingsValues;

interface SettingFieldMeta {
  key: SettingKey;
  min: number;
  max: number;
}

const SETTINGS_GROUPS: { titleKey: string; fields: SettingFieldMeta[] }[] = [
  {
    titleKey: "settingsGroupConcurrency",
    fields: [
      { key: "max_global_concurrency", min: 1, max: 50 },
      { key: "max_user_concurrency", min: 1, max: 20 },
    ],
  },
  {
    titleKey: "settingsGroupUploads",
    fields: [
      { key: "max_upload_mb", min: 1, max: 500 },
      { key: "max_request_mb", min: 1, max: 1000 },
      { key: "max_pdf_pages", min: 1, max: 10000 },
    ],
  },
  {
    titleKey: "settingsGroupStorage",
    fields: [
      { key: "max_transfer_mb", min: 10, max: 10240 },
      { key: "max_transfer_hours", min: 1, max: 720 },
      { key: "user_max_documents", min: 1, max: 1000 },
      { key: "user_max_storage_mb", min: 10, max: 50000 },
      { key: "user_doc_retention_days", min: 1, max: 365 },
    ],
  },
  {
    titleKey: "settingsGroupSecurity",
    fields: [
      { key: "login_rate_limit_attempts", min: 3, max: 100 },
      { key: "login_rate_limit_window_seconds", min: 30, max: 3600 },
      { key: "jwt_access_expire_minutes", min: 5, max: 240 },
      { key: "audit_log_retention_days", min: 1, max: 365 },
    ],
  },
];

export default function AdminPage() {
  const t = useTranslations("admin");
  const locale = useLocale();
  const router = useRouter();
  const { user } = useAuth();

  const [tab, setTab] = useState<"users" | "tickets" | "settings" | "logs">("users");
  const [status, setStatus] = useState<SystemStatusResponse | null>(null);
  const [users, setUsers] = useState<UserProfile[]>([]);
  const [logs, setLogs] = useState<AuditLogQueryResponse | null>(null);
  const [feedbackConfig, setFeedbackConfig] = useState<FeedbackConfigResponse | null>(null);
  const [settingsData, setSettingsData] = useState<RuntimeSettingsResponse | null>(null);
  const [draftSettings, setDraftSettings] = useState<RuntimeSettingsValues | null>(null);
  const [savingSettings, setSavingSettings] = useState(false);
  const [settingsMsg, setSettingsMsg] = useState<string | null>(null);
  const [settingsError, setSettingsError] = useState<string | null>(null);

  const [selectedDay, setSelectedDay] = useState("");
  const [userFilter, setUserFilter] = useState("");
  const [error, setError] = useState<string | null>(null);

  const [newUsername, setNewUsername] = useState("");
  const [newFullName, setNewFullName] = useState("");
  const [newEmail, setNewEmail] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [newRole, setNewRole] = useState<UserRole>("user");

  const loadAll = useCallback(async () => {
    const [st, us, cfg, fbCfg] = await Promise.all([
      apiRequest<SystemStatusResponse>("/admin/status"),
      apiRequest<UserProfile[]>("/admin/users"),
      apiRequest<RuntimeSettingsResponse>("/admin/settings"),
      apiRequest<FeedbackConfigResponse>("/feedback/config"),
    ]);
    setStatus(st);
    setUsers(us);
    setSettingsData(cfg);
    setDraftSettings(cfg.values);
    setFeedbackConfig(fbCfg);
  }, []);

  const loadLogs = useCallback(async () => {
    const params = new URLSearchParams();
    if (selectedDay) params.set("day", selectedDay);
    if (userFilter.trim()) params.set("username", userFilter.trim());
    const res = await apiRequest<AuditLogQueryResponse>(`/admin/logs?${params.toString()}`);
    setLogs(res);
  }, [selectedDay, userFilter]);

  useEffect(() => {
    if (user && user.role !== "admin") {
      router.replace(`/${locale}/dashboard`);
      return;
    }
    if (user?.role === "admin") {
      void loadAll();
      void loadLogs();
    }
  }, [user, locale, router, loadAll, loadLogs]);

  async function handleCreateUser(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await apiRequest("/admin/users", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          username: newUsername,
          full_name: newFullName,
          email: newEmail || null,
          password: newPassword,
          role: newRole,
        }),
      });
      setNewUsername("");
      setNewFullName("");
      setNewEmail("");
      setNewPassword("");
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create user");
    }
  }

  async function toggleActive(target: UserProfile) {
    await apiRequest(`/admin/users/${target.id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ is_active: !target.is_active }),
    });
    await loadAll();
  }

  async function toggleRole(target: UserProfile) {
    const nextRole: UserRole = target.role === "admin" ? "user" : "admin";
    await apiRequest(`/admin/users/${target.id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ role: nextRole }),
    });
    await loadAll();
  }

  async function removeUser(id: string) {
    await apiRequest(`/admin/users/${id}`, { method: "DELETE" });
    await loadAll();
  }

  async function handleSaveSettings(e: React.FormEvent) {
    e.preventDefault();
    if (!draftSettings) return;
    setSettingsError(null);
    setSettingsMsg(null);
    setSavingSettings(true);
    try {
      const updated = await apiRequest<RuntimeSettingsResponse>("/admin/settings", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(draftSettings),
      });
      setSettingsData(updated);
      setDraftSettings(updated.values);
      setSettingsMsg(t("settingsSaved"));
      await loadAll();
    } catch (err) {
      setSettingsError(err instanceof ApiError ? err.message : "Failed to save settings");
    } finally {
      setSavingSettings(false);
    }
  }

  async function handleResetSettings() {
    setSettingsError(null);
    setSettingsMsg(null);
    setSavingSettings(true);
    try {
      const reset = await apiRequest<RuntimeSettingsResponse>("/admin/settings/reset", {
        method: "POST",
      });
      setSettingsData(reset);
      setDraftSettings(reset.values);
      setSettingsMsg(t("settingsResetDone"));
      await loadAll();
    } catch (err) {
      setSettingsError(err instanceof ApiError ? err.message : "Failed to reset settings");
    } finally {
      setSavingSettings(false);
    }
  }

  return (
    <AppShell>
      <div className="mb-6 flex items-center justify-between">
        <h1 className="text-2xl font-bold text-slate-900">{t("heading")}</h1>
        <button
          type="button"
          onClick={() => {
            void loadAll();
            void loadLogs();
          }}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          {t("refresh")}
        </button>
      </div>

      {status && (
        <div className="mb-8 grid auto-rows-fr gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <div className="flex h-full flex-col justify-between rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="flex items-center gap-2 text-xs font-semibold text-slate-500">
              <Activity className="h-4 w-4 text-brand-600" />
              {t("activeProcesses")}
            </div>
            <div className="mt-2 text-2xl font-bold text-slate-900">
              {status.active_jobs} / {status.max_global_concurrency}
            </div>
          </div>

          <div className="flex h-full flex-col justify-between rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="flex items-center gap-2 text-xs font-semibold text-slate-500">
              <Clock className="h-4 w-4 text-amber-500" />
              {t("queuedProcesses")}
            </div>
            <div className="mt-2 text-2xl font-bold text-slate-900">{status.queued_jobs}</div>
          </div>

          <div className="flex h-full flex-col justify-between rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="flex items-center gap-2 text-xs font-semibold text-slate-500">
              <Users className="h-4 w-4 text-sky-600" />
              {t("totalUsers")}
            </div>
            <div className="mt-2 text-2xl font-bold text-slate-900">{status.total_users}</div>
          </div>

          <div className="flex h-full flex-col justify-between rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="flex items-center gap-2 text-xs font-semibold text-slate-500">
              <Shield className="h-4 w-4 text-indigo-600" />
              {t("authMode")}
            </div>
            <div className="mt-2 font-mono text-sm font-bold text-slate-900">
              {status.auth_mode} ({status.ad_enabled ? "AD ON" : "AD OFF"})
            </div>
          </div>
        </div>
      )}

      <div className="mb-6 grid grid-cols-2 gap-1.5 rounded-2xl border border-slate-200 bg-white p-1.5 shadow-sm sm:grid-cols-4">
        <button
          type="button"
          onClick={() => setTab("users")}
          className={`flex h-10 w-full min-w-0 items-center justify-center gap-1.5 rounded-xl px-3 text-center text-xs font-semibold transition sm:text-sm ${
            tab === "users" ? "bg-brand-600 text-white shadow-sm" : "text-slate-700 hover:bg-slate-100"
          }`}
        >
          <span className="truncate">{t("usersTab")}</span>
        </button>
        <button
          type="button"
          onClick={() => setTab("tickets")}
          className={`flex h-10 w-full min-w-0 items-center justify-center gap-1.5 rounded-xl px-3 text-center text-xs font-semibold transition sm:text-sm ${
            tab === "tickets" ? "bg-brand-600 text-white shadow-sm" : "text-slate-700 hover:bg-slate-100"
          }`}
        >
          <MessageSquarePlus className="h-4 w-4 shrink-0" />
          <span className="truncate">{t("ticketsTab")}</span>
        </button>
        <button
          type="button"
          onClick={() => setTab("settings")}
          className={`flex h-10 w-full min-w-0 items-center justify-center gap-1.5 rounded-xl px-3 text-center text-xs font-semibold transition sm:text-sm ${
            tab === "settings" ? "bg-brand-600 text-white shadow-sm" : "text-slate-700 hover:bg-slate-100"
          }`}
        >
          <SlidersHorizontal className="h-4 w-4 shrink-0" />
          <span className="truncate">{t("settingsTab")}</span>
        </button>
        <button
          type="button"
          onClick={() => setTab("logs")}
          className={`flex h-10 w-full min-w-0 items-center justify-center gap-1.5 rounded-xl px-3 text-center text-xs font-semibold transition sm:text-sm ${
            tab === "logs" ? "bg-brand-600 text-white shadow-sm" : "text-slate-700 hover:bg-slate-100"
          }`}
        >
          <span className="truncate">{t("logsTab")}</span>
        </button>
      </div>

      {tab === "users" ? (
        <div className="space-y-6">
          <form
            onSubmit={(e) => void handleCreateUser(e)}
            className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm"
          >
            <h2 className="mb-4 text-sm font-bold text-slate-900">{t("createUser")}</h2>
            {error && (
              <div className="mb-3 rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">{error}</div>
            )}
            <div className="grid gap-3 md:grid-cols-5">
              <input
                type="text"
                required
                placeholder={t("username")}
                value={newUsername}
                onChange={(e) => setNewUsername(e.target.value)}
                className="rounded-xl border border-slate-300 px-3 py-2 text-sm"
              />
              <input
                type="text"
                placeholder={t("fullName")}
                value={newFullName}
                onChange={(e) => setNewFullName(e.target.value)}
                className="rounded-xl border border-slate-300 px-3 py-2 text-sm"
              />
              <input
                type="email"
                placeholder={t("email")}
                value={newEmail}
                onChange={(e) => setNewEmail(e.target.value)}
                className="rounded-xl border border-slate-300 px-3 py-2 text-sm"
              />
              <input
                type="password"
                required
                placeholder={t("password")}
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                className="rounded-xl border border-slate-300 px-3 py-2 text-sm"
              />
              <div className="flex gap-2">
                <select
                  value={newRole}
                  onChange={(e) => setNewRole(e.target.value as UserRole)}
                  className="rounded-xl border border-slate-300 px-3 py-2 text-sm"
                >
                  <option value="user">USER</option>
                  <option value="admin">ADMIN</option>
                </select>
                <button
                  type="submit"
                  className="flex-1 rounded-xl bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-700"
                >
                  {t("add")}
                </button>
              </div>
            </div>
          </form>

          <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-500">
                  <tr>
                    <th className="px-5 py-3">{t("username")}</th>
                    <th className="px-5 py-3">{t("fullName")}</th>
                    <th className="px-5 py-3">{t("source")}</th>
                    <th className="px-5 py-3">{t("role")}</th>
                    <th className="px-5 py-3">{t("status")}</th>
                    <th className="px-5 py-3 text-right"></th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {users.map((u) => (
                    <tr key={u.id}>
                      <td className="px-5 py-3 font-medium text-slate-900">{u.username}</td>
                      <td className="px-5 py-3 text-slate-600">{u.full_name}</td>
                      <td className="px-5 py-3 text-xs font-semibold uppercase text-slate-500">{u.auth_source}</td>
                      <td className="px-5 py-3">
                        <button
                          type="button"
                          disabled={u.id === user?.id}
                          onClick={() => void toggleRole(u)}
                          className="rounded-md bg-slate-100 px-2.5 py-1 text-xs font-semibold uppercase text-slate-700 hover:bg-slate-200 disabled:opacity-50"
                        >
                          {u.role}
                        </button>
                      </td>
                      <td className="px-5 py-3">
                        <button
                          type="button"
                          disabled={u.id === user?.id}
                          onClick={() => void toggleActive(u)}
                          className={`rounded-md px-2.5 py-1 text-xs font-semibold ${
                            u.is_active ? "bg-emerald-50 text-emerald-700" : "bg-rose-50 text-rose-700"
                          }`}
                        >
                          {u.is_active ? t("active") : t("disabled")}
                        </button>
                      </td>
                      <td className="px-5 py-3 text-right">
                        {u.id !== user?.id && (
                          <button
                            type="button"
                            onClick={() => void removeUser(u.id)}
                            className="rounded p-1.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                          >
                            <Trash2 className="h-4 w-4" />
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      ) : tab === "tickets" ? (
        <div className="space-y-6">
          <FeedbackEmailCard config={feedbackConfig} isAdmin={true} onUpdated={setFeedbackConfig} />
          <AdminTicketManager />
        </div>
      ) : tab === "settings" && draftSettings && settingsData ? (
        <form onSubmit={(e) => void handleSaveSettings(e)} className="space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-sky-200 bg-sky-50 px-5 py-3.5 text-xs text-sky-900">
            <span className="font-medium">{t("settingsLiveNotice")}</span>
            {settingsData.updated_at && (
              <span className="font-mono text-[11px] text-sky-700">
                {t("settingsLastUpdated")}: {new Date(settingsData.updated_at).toLocaleString()}
                {settingsData.updated_by ? ` (${settingsData.updated_by})` : ""}
              </span>
            )}
          </div>

          {settingsError && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-700">
              {settingsError}
            </div>
          )}

          {settingsMsg && (
            <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-medium text-emerald-700">
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              <span>{settingsMsg}</span>
            </div>
          )}

          <div className="grid gap-6 lg:grid-cols-2">
            {SETTINGS_GROUPS.map((group) => (
              <div
                key={group.titleKey}
                className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm"
              >
                <h2 className="mb-4 text-sm font-bold text-slate-900">{t(group.titleKey)}</h2>
                <div className="space-y-3.5">
                  {group.fields.map((field) => {
                    const isOverridden = settingsData.overridden_keys.includes(field.key);
                    const defaultVal = settingsData.defaults[field.key];
                    return (
                      <div key={field.key} className="flex items-center justify-between gap-4">
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-2">
                            <label
                              htmlFor={`setting-${field.key}`}
                              className="text-xs font-semibold text-slate-700"
                            >
                              {t(`field_${field.key}`)}
                            </label>
                            {isOverridden && (
                              <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800">
                                {t("settingsCustomBadge")}
                              </span>
                            )}
                          </div>
                          <div className="text-[11px] text-slate-400">
                            {field.min}–{field.max} · {t("settingsDefaultLabel")}: {defaultVal}
                          </div>
                        </div>
                        <input
                          id={`setting-${field.key}`}
                          type="number"
                          min={field.min}
                          max={field.max}
                          required
                          value={draftSettings[field.key]}
                          onChange={(e) => {
                            const parsed = Number.parseInt(e.target.value, 10);
                            setDraftSettings((prev) =>
                              prev
                                ? {
                                    ...prev,
                                    [field.key]: Number.isNaN(parsed) ? field.min : parsed,
                                  }
                                : prev
                            );
                          }}
                          className="w-28 rounded-xl border border-slate-300 px-3 py-1.5 text-right font-mono text-sm font-semibold text-slate-900 focus:border-brand-600 focus:outline-none"
                        />
                      </div>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>

          <div className="flex flex-wrap items-center justify-end gap-3">
            <button
              type="button"
              disabled={savingSettings || settingsData.overridden_keys.length === 0}
              onClick={() => void handleResetSettings()}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              {t("settingsReset")}
            </button>
            <button
              type="submit"
              disabled={savingSettings}
              className="inline-flex items-center gap-1.5 rounded-xl bg-brand-600 px-5 py-2.5 text-xs font-semibold text-white shadow-sm hover:bg-brand-700 disabled:opacity-60"
            >
              <Save className="h-3.5 w-3.5" />
              {savingSettings ? t("settingsSaving") : t("settingsSave")}
            </button>
          </div>
        </form>
      ) : (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
            <select
              value={selectedDay}
              onChange={(e) => setSelectedDay(e.target.value)}
              className="rounded-xl border border-slate-300 px-3 py-2 text-sm"
            >
              <option value="">{t("allDates")}</option>
              {logs?.available_dates.map((d) => (
                <option key={d} value={d}>
                  {d}
                </option>
              ))}
            </select>
            <input
              type="text"
              placeholder={t("filterUser")}
              value={userFilter}
              onChange={(e) => setUserFilter(e.target.value)}
              className="rounded-xl border border-slate-300 px-3 py-2 text-sm"
            />
            {selectedDay && (
              <a
                href={auditLogDownloadUrl(selectedDay)}
                className="ml-auto inline-flex items-center gap-1.5 rounded-xl bg-brand-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-brand-700"
              >
                <Download className="h-3.5 w-3.5" />
                {t("downloadJsonl")} ({selectedDay})
              </a>
            )}
          </div>

          <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-200 bg-slate-50 uppercase text-slate-500">
                  <tr>
                    <th className="px-4 py-3">{t("colTime")}</th>
                    <th className="px-4 py-3">{t("colUser")}</th>
                    <th className="px-4 py-3">{t("colEvent")}</th>
                    <th className="px-4 py-3">{t("colStatus")}</th>
                    <th className="px-4 py-3">{t("colDuration")}</th>
                    <th className="px-4 py-3">{t("colIp")}</th>
                    <th className="px-4 py-3">{t("colError")}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 font-mono">
                  {logs?.entries.map((entry, idx) => (
                    <tr key={`${entry.ts}-${idx}`} className="hover:bg-slate-50">
                      <td className="whitespace-nowrap px-4 py-2.5 text-slate-600">
                        {new Date(entry.ts).toLocaleString()}
                      </td>
                      <td className="px-4 py-2.5 font-semibold text-slate-900">{entry.username || "system"}</td>
                      <td className="px-4 py-2.5 text-slate-700">
                        {entry.event}
                        {entry.tool ? ` · ${entry.tool}` : ""}
                      </td>
                      <td className="px-4 py-2.5">
                        <span
                          className={`rounded px-2 py-0.5 font-semibold ${
                            entry.status === "success"
                              ? "bg-emerald-50 text-emerald-700"
                              : "bg-rose-50 text-rose-700"
                          }`}
                        >
                          {entry.status}
                        </span>
                      </td>
                      <td className="px-4 py-2.5 text-slate-600">
                        {entry.duration_ms != null ? `${entry.duration_ms}ms` : "—"}
                      </td>
                      <td className="px-4 py-2.5 text-slate-500">{entry.ip || "—"}</td>
                      <td className="max-w-xs truncate px-4 py-2.5 text-rose-600">{entry.error || ""}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </AppShell>
  );
}
