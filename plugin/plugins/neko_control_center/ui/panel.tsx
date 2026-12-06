import {
  Page,
  Card,
  Grid,
  Stack,
  Text,
  Tip,
  Alert,
  StatCard,
  StatusBadge,
  Button,
  Field,
  Input,
  Switch,
  RefreshButton,
  useForm,
  useEffect,
  useState,
  useToast,
  useConfirm,
} from "@neko/plugin-ui"
import type { HostedAction, PluginSurfaceProps } from "@neko/plugin-ui"

type CenterConfig = {
  executable_path?: string
  development_executable_path?: string
  auto_start?: boolean
  pipe_name?: string
  pipe_timeout_seconds?: number
  probe_timeout_seconds?: number
  pipe_retry_delay_ms?: number
  overlay_status_poll_seconds?: number
  overlay_default_visible?: boolean
}

type OverlayState = {
  status?: string
  supported?: boolean
  enabled?: boolean
  visible?: boolean
  component_count?: number
  desktop_component_count?: number
  displays?: unknown
}

type CenterState = {
  mode?: "managed" | "attached" | "detached" | string
  platform?: string
  transport?: string
  running?: boolean
  protocol?: string | null
  protocol_version?: number | null
  overlay_status?: string
  overlay?: OverlayState
  managed?: {
    managed?: boolean
    pid?: number | null
    executable?: string | null
    source?: string | null
    launched_at?: string | null
  }
  native?: {
    available?: boolean
    pipe_name?: string | null
    version?: string | number | null
    protocol?: string | null
    protocol_version?: number | null
    native_process_id?: number | null
    module_ready?: boolean | null
    data_directory?: string | null
    island_visible?: boolean | null
    probed_at?: string
    error_code?: string | null
    module_errors?: Record<string, unknown> | unknown[]
    software_update?: unknown
    timers?: unknown
  }
  executable?: string | null
  executable_exists?: boolean
  install_directory?: string | null
  config?: CenterConfig
  capabilities?: Record<string, boolean>
  supported_pipe_commands?: string[]
  logs?: Array<{ time?: string; level?: string; message?: string }>
  start_pending?: boolean
}

const defaultConfigForm = {
  executable_path: "",
  development_executable_path: "",
  auto_start: false,
  pipe_name: "",
  pipe_timeout_seconds: "1",
  probe_timeout_seconds: "4",
  pipe_retry_delay_ms: "120",
  overlay_status_poll_seconds: "0",
  overlay_default_visible: true,
}

type ConfigFormValues = typeof defaultConfigForm

function actionById(actions: HostedAction[], id: string): HostedAction | undefined {
  return actions.find((action) => action.id === id || action.entry_id === id)
}

function unwrapActionResult(envelope: any): Record<string, any> {
  if (envelope && typeof envelope === "object") {
    if (envelope.result && typeof envelope.result === "object") return envelope.result
    return envelope
  }
  return {}
}

function errorMessage(err: unknown, t: (key: string) => string): string {
  const raw = err instanceof Error ? err.message : String(err)
  const known: Record<string, string> = {
    executable_not_found: "panel.errors.executableNotFound",
    launch_failed: "panel.errors.launchFailed",
    pipe_unavailable: "panel.errors.pipeUnavailable",
    pipe_not_found: "panel.errors.pipeUnavailable",
    pipe_busy: "panel.errors.pipeUnavailable",
    pipe_timeout: "panel.errors.pipeTimeout",
    pipe_disconnected: "panel.errors.pipeUnavailable",
    protocol_error: "panel.errors.protocolError",
    unsupported: "panel.errors.actionUnavailable",
    command_failed: "panel.errors.commandFailed",
    config_update_failed: "panel.errors.configUpdateFailed",
    open_directory_failed: "panel.errors.openDirectoryFailed",
    opener_unavailable: "panel.errors.openerUnavailable",
    pipe_permission_denied: "panel.errors.pipePermissionDenied",
    pipe_path_too_long: "panel.errors.pipePathTooLong",
  }
  return t(known[raw] || "panel.errors.unknown")
}

function formatDisplays(displays: unknown): string {
  if (!Array.isArray(displays)) return "-"
  const labels = displays.map((display) => {
    if (typeof display === "string") return display
    if (!display || typeof display !== "object") return ""
    const value = display as Record<string, unknown>
    const name = value.label ?? value.name ?? value.id
    const size = value.width && value.height ? `${String(value.width)}x${String(value.height)}` : ""
    return [name, size].filter(Boolean).join(" ")
  }).filter(Boolean)
  return labels.length > 0 ? labels.join(", ") : "-"
}

export default function NekoControlCenterPanel(props: PluginSurfaceProps<CenterState>) {
  const { state, actions, t } = props
  const safeState = state || {}
  const config = safeState.config || {}
  const native = safeState.native || {}
  const overlay = safeState.overlay || {}
  const capabilities = safeState.capabilities || {}
  const isWindows = safeState.platform === "windows"
  const isLegacy = safeState.protocol === "legacy-windows-v1"
  const isTauri = safeState.protocol === "tauri-v1"
  const overlayStatus = overlay.status || safeState.overlay_status || "unsupported"
  const overlayStatusKey = ["disabled", "hidden", "visible", "unsupported", "error"].includes(overlayStatus)
    ? overlayStatus
    : "unsupported"
  const logs = Array.isArray(safeState.logs) ? safeState.logs : []
  const toast = useToast()
  const confirm = useConfirm()
  const configForm = useForm<ConfigFormValues>(defaultConfigForm)
  const [busy, setBusy] = useState("")
  const startAction = actionById(actions || [], "start_center")
  const reloadAction = actionById(actions || [], "reload_modules")
  const updateAction = actionById(actions || [], "check_updates")
  const directoryAction = actionById(actions || [], "open_install_directory")
  const saveAction = actionById(actions || [], "update_config")

  useEffect(() => {
    configForm.setValues({
      executable_path: String(config.executable_path || ""),
      development_executable_path: String(config.development_executable_path || ""),
      auto_start: !!config.auto_start,
      pipe_name: String(config.pipe_name || ""),
      pipe_timeout_seconds: String(config.pipe_timeout_seconds ?? 1),
      probe_timeout_seconds: String(config.probe_timeout_seconds ?? 4),
      pipe_retry_delay_ms: String(config.pipe_retry_delay_ms ?? 120),
      overlay_status_poll_seconds: String(config.overlay_status_poll_seconds ?? 0),
      overlay_default_visible: config.overlay_default_visible ?? true,
    })
  }, [
    config.executable_path,
    config.development_executable_path,
    config.auto_start,
    config.pipe_name,
    config.pipe_timeout_seconds,
    config.probe_timeout_seconds,
    config.pipe_retry_delay_ms,
    config.overlay_status_poll_seconds,
    config.overlay_default_visible,
  ])

  const overlayPollSeconds = Number(config.overlay_status_poll_seconds ?? 0)
  useEffect(() => {
    if (!safeState.running || !Number.isFinite(overlayPollSeconds) || overlayPollSeconds <= 0) return
    const timer = setInterval(() => {
      void props.api.refresh().catch(() => undefined)
    }, overlayPollSeconds * 1000)
    return () => clearInterval(timer)
  }, [overlayPollSeconds, safeState.running, props.api.refresh])

  async function runAction(actionId: string, confirmFirst = false, payload: Record<string, unknown> = {}) {
    const action = actionById(actions || [], actionId)
    if (!action) {
      toast.error(t("panel.errors.actionUnavailable"))
      return
    }
    if (confirmFirst) {
      const accepted = await confirm({
        title: t("panel.confirm.title"),
        message: t("panel.confirm.message"),
        tone: "warning",
        confirmLabel: t("panel.confirm.accept"),
        cancelLabel: t("panel.confirm.cancel"),
      })
      if (!accepted) return
    }
    setBusy(actionId)
    try {
      unwrapActionResult(await props.api.call(actionId, payload))
      await props.api.refresh()
      toast.success(t("panel.messages.done"))
    } catch (err) {
      toast.error(errorMessage(err, t))
    } finally {
      setBusy("")
    }
  }

  async function saveConfig() {
    if (!saveAction) {
      toast.error(t("panel.errors.actionUnavailable"))
      return
    }
    const pipeTimeout = Number(configForm.values.pipe_timeout_seconds)
    const probeTimeout = Number(configForm.values.probe_timeout_seconds)
    const retryDelay = Number(configForm.values.pipe_retry_delay_ms)
    const overlayPollSeconds = Number(configForm.values.overlay_status_poll_seconds)
    if (
      !Number.isFinite(pipeTimeout) || pipeTimeout < 0.1 || pipeTimeout > 4 ||
      !Number.isFinite(probeTimeout) || probeTimeout < 0.5 || probeTimeout > 8 ||
      !Number.isInteger(retryDelay) || retryDelay < 0 || retryDelay > 2000 ||
      !Number.isFinite(overlayPollSeconds) || overlayPollSeconds < 0 || overlayPollSeconds > 60
    ) {
      toast.error(t("panel.errors.invalidConfig"))
      return
    }
    setBusy("update_config")
    try {
      unwrapActionResult(await props.api.call("update_config", {
        executable_path: configForm.values.executable_path.trim(),
        development_executable_path: configForm.values.development_executable_path.trim(),
        auto_start: !!configForm.values.auto_start,
        pipe_name: configForm.values.pipe_name.trim(),
        pipe_timeout_seconds: pipeTimeout,
        probe_timeout_seconds: probeTimeout,
        pipe_retry_delay_ms: retryDelay,
        overlay_status_poll_seconds: overlayPollSeconds,
        overlay_default_visible: !!configForm.values.overlay_default_visible,
      }))
      await props.api.refresh()
      toast.success(t("panel.messages.configSaved"))
    } catch (err) {
      toast.error(errorMessage(err, t))
    } finally {
      setBusy("")
    }
  }

  const modeLabel = safeState.mode === "managed"
    ? t("panel.mode.managed")
    : safeState.mode === "attached"
      ? t("panel.mode.attached")
      : t("panel.mode.detached")
  const moduleErrorCount = Array.isArray(native.module_errors)
    ? native.module_errors.length
    : native.module_errors && typeof native.module_errors === "object"
      ? Object.keys(native.module_errors).length
      : 0

  return (
    <Page title={t("panel.title")} subtitle={t("panel.subtitle")}>
      {!safeState.running ? (
        <Alert tone="warning">
          {t("panel.nativeUnavailable")}
          {native.error_code ? ` (${native.error_code})` : ""}
        </Alert>
      ) : null}
      {safeState.start_pending ? <Alert tone="info">{t("panel.startPending")}</Alert> : null}
      {!isWindows ? <Alert tone="info">{t("panel.unixNotice")}</Alert> : null}

      <Grid cols={4}>
        <StatCard
          label={t("panel.stats.mode")}
          value={<StatusBadge tone={safeState.mode === "managed" ? "primary" : safeState.running ? "success" : "warning"} label={modeLabel} />}
        />
        <StatCard
          label={t("panel.stats.native")}
          value={<StatusBadge tone={safeState.running ? "success" : "warning"} label={safeState.running ? t("panel.common.ready") : t("panel.common.unknown")} />}
        />
        <StatCard
          label={t("panel.stats.modules")}
          value={isLegacy ? <StatusBadge tone={native.module_ready ? "success" : "warning"} label={native.module_ready ? t("panel.common.ready") : t("panel.common.notReady")} /> : <StatusBadge tone="neutral" label={t("panel.common.notApplicable")} />}
        />
        <StatCard label={t("panel.stats.nativePid")} value={native.native_process_id ?? "-"} />
      </Grid>

      <Card title={t("panel.overlay.title")}>
        <Stack>
          <StatusBadge
            tone={overlayStatusKey === "visible" ? "success" : overlayStatusKey === "error" || overlayStatusKey === "hidden" ? "warning" : "neutral"}
            label={t(`panel.overlay.status.${overlayStatusKey}`)}
          />
          <Text>{t("panel.overlay.note")}</Text>
          <Text>{t("panel.overlay.visibility")}: {overlay.visible === true ? t("panel.overlay.status.visible") : overlay.visible === false ? t("panel.overlay.status.hidden") : t("panel.common.unknown")}</Text>
          <Text>{t("panel.overlay.componentCount")}: {overlay.component_count ?? "-"}</Text>
          <Text>{t("panel.overlay.desktopComponentCount")}: {overlay.desktop_component_count ?? "-"}</Text>
          <Text>{t("panel.overlay.displays")}: {formatDisplays(overlay.displays)}</Text>
          <Grid cols={2}>
            <Button
              tone={config.overlay_default_visible === false ? "primary" : "secondary"}
              disabled={!!busy || !isTauri || !capabilities.overlay_visibility}
              onClick={() => runAction("set_overlay_visible", false, { visible: true })}
            >
              {t("panel.overlay.show")}
            </Button>
            <Button
              tone={config.overlay_default_visible !== false ? "primary" : "secondary"}
              disabled={!!busy || !isTauri || !capabilities.overlay_visibility}
              onClick={() => runAction("set_overlay_visible", false, { visible: false })}
            >
              {t("panel.overlay.hide")}
            </Button>
            <Button disabled={!!busy || !isTauri || !capabilities.open_overlay_settings} onClick={() => runAction("open_overlay_settings")}>
              {t("panel.overlay.settings")}
            </Button>
            <Button disabled={!!busy || !isTauri || !capabilities.test_notification} onClick={() => runAction("test_notification")}>
              {t("panel.overlay.testNotification")}
            </Button>
          </Grid>
          {!isTauri ? <Tip>{t("panel.overlay.legacyNotice")}</Tip> : null}
        </Stack>
      </Card>

      <Card title={t("panel.controls.title")}>
        <Stack>
          <Text>{t("panel.controls.note")}</Text>
          <Text>{t("panel.controls.nativePidNote")}</Text>
          <Grid cols={2}>
            <Button tone="primary" disabled={!!busy || !startAction || !capabilities.open_center} onClick={() => runAction("start_center")}>
              {t("panel.actions.start")}
            </Button>
            <Button disabled={!!busy || !reloadAction || !capabilities.module_refresh} onClick={() => runAction("reload_modules", true)}>
              {t("panel.actions.reloadModules")}
            </Button>
            <Button disabled={!!busy || !updateAction || !capabilities.check_update} onClick={() => runAction("check_updates")}>
              {t("panel.actions.checkUpdates")}
            </Button>
            <Button disabled={!!busy || !directoryAction || !capabilities.open_install_directory} onClick={() => runAction("open_install_directory")}>
              {t("panel.actions.openDirectory")}
            </Button>
          </Grid>
          <RefreshButton />
        </Stack>
      </Card>

      <Grid cols={2}>
        <Card title={t("panel.details.title")}>
          <Stack>
            <Text>{t("panel.details.executable")}: {safeState.executable || "-"}</Text>
            <Text>{t("panel.details.directory")}: {safeState.install_directory || "-"}</Text>
            <Text>{t("panel.details.dataDirectory")}: {native.data_directory || "-"}</Text>
            <Text>{t("panel.details.appVersion")}: {native.version ?? "-"}</Text>
            <Text>{t("panel.details.protocol")}: {native.protocol ?? "-"}{native.protocol_version ? ` (v${native.protocol_version})` : ""}</Text>
            <Text>{t("panel.details.pipe")}: {native.pipe_name || "-"}</Text>
            <Text>{t("panel.details.platform")}: {safeState.platform || "-"}</Text>
            <Text>{t("panel.details.transport")}: {safeState.transport || "-"}</Text>
            <Text>{t("panel.details.probedAt")}: {native.probed_at || "-"}</Text>
            <Text>{t("panel.details.managedPid")}: {safeState.managed?.pid ?? "-"}</Text>
            <Text>{t("panel.details.moduleErrors")}: {isLegacy ? moduleErrorCount : t("panel.common.notApplicable")}</Text>
          </Stack>
        </Card>

        <Card title={t("panel.capabilities.title")}>
          <Stack>
            <Text>{t("panel.capabilities.nativeState")}: {capabilities.native_state ? t("panel.common.supported") : t("panel.common.unavailable")}</Text>
            <Text>{t("panel.capabilities.moduleRefresh")}: {capabilities.module_refresh ? t("panel.common.supported") : t("panel.common.unavailable")}</Text>
            <Text>{t("panel.capabilities.checkUpdate")}: {capabilities.check_update ? t("panel.common.supported") : t("panel.common.unavailable")}</Text>
            <Text>{t("panel.capabilities.windowsModules")}: {capabilities.windows_modules ? t("panel.common.supported") : t("panel.common.notApplicable")}</Text>
            <Text>{t("panel.capabilities.overlayVisibility")}: {capabilities.overlay_visibility ? t("panel.common.supported") : t("panel.common.unavailable")}</Text>
            <Text>{t("panel.capabilities.overlaySettings")}: {capabilities.open_overlay_settings ? t("panel.common.supported") : t("panel.common.unavailable")}</Text>
            <Text>{t("panel.capabilities.testNotification")}: {capabilities.test_notification ? t("panel.common.supported") : t("panel.common.unavailable")}</Text>
            <Text>{t("panel.capabilities.systemMetrics")}: {capabilities.system_metrics ? t("panel.common.supported") : t("panel.common.unavailable")}</Text>
            {!isWindows ? <Tip>{t("panel.capabilities.unixDegraded")}</Tip> : null}
            <Tip>{t("panel.capabilities.boundary")}</Tip>
          </Stack>
        </Card>
      </Grid>

      <Card title={t("panel.config.title")}>
        <Stack>
          <Field label={t("panel.config.executable")} help={t("panel.config.executableHelp")}>
            <Input value={configForm.values.executable_path} disabled={!!busy} onChange={(value) => configForm.setField("executable_path", value)} />
          </Field>
          <Field label={t("panel.config.development")} help={t("panel.config.developmentHelp")}>
            <Input value={configForm.values.development_executable_path} disabled={!!busy} onChange={(value) => configForm.setField("development_executable_path", value)} />
          </Field>
          <Field label={isWindows ? t("panel.config.pipe") : t("panel.config.socket")} help={isWindows ? t("panel.config.pipeHelp") : t("panel.config.socketHelp")}>
            <Input value={configForm.values.pipe_name} disabled={!!busy} onChange={(value) => configForm.setField("pipe_name", value)} />
          </Field>
          <Field label={t("panel.config.pipeTimeout")}>
            <Input value={configForm.values.pipe_timeout_seconds} disabled={!!busy} onChange={(value) => configForm.setField("pipe_timeout_seconds", value)} />
          </Field>
          <Field label={t("panel.config.probeTimeout")}>
            <Input value={configForm.values.probe_timeout_seconds} disabled={!!busy} onChange={(value) => configForm.setField("probe_timeout_seconds", value)} />
          </Field>
          <Field label={t("panel.config.retryDelay")}>
            <Input value={configForm.values.pipe_retry_delay_ms} disabled={!!busy} onChange={(value) => configForm.setField("pipe_retry_delay_ms", value)} />
          </Field>
          <Field label={t("panel.config.overlayPoll")} help={t("panel.config.overlayPollHelp")}>
            <Input value={configForm.values.overlay_status_poll_seconds} disabled={!!busy} onChange={(value) => configForm.setField("overlay_status_poll_seconds", value)} />
          </Field>
          <Switch checked={configForm.values.overlay_default_visible} label={t("panel.config.overlayDefaultVisible")} disabled={!!busy} onChange={(value) => configForm.setField("overlay_default_visible", value)} />
          <Tip>{t("panel.config.overlayDefaultVisibleHelp")}</Tip>
          <Switch checked={configForm.values.auto_start} label={t("panel.config.autoStart")} disabled={!!busy} onChange={(value) => configForm.setField("auto_start", value)} />
          <Tip>{t("panel.config.autoStartHelp")}</Tip>
          <Button tone="success" disabled={!!busy || !saveAction} onClick={saveConfig}>
            {t("panel.actions.save")}
          </Button>
        </Stack>
      </Card>

      <Card title={t("panel.logs.title")}>
        <Stack>
          {logs.length === 0 ? <Text>{t("panel.logs.empty")}</Text> : null}
          {logs.map((entry, index) => (
            <Text key={`${entry.time || index}-${index}`}>
              [{entry.time || "-"}] {entry.level || "info"}: {entry.message || ""}
            </Text>
          ))}
        </Stack>
      </Card>
    </Page>
  )
}
