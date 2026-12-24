import { OctagonX, Pause, Play } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, api, type ApiErrorKind, type SafetyCommand, type SafetyView, type Status } from "../../api/client";
import { formatShort } from "../../lib/format";
import { lossLockKey } from "../../lib/lossLock";
import { Button } from "../ui/Button";
import { Card } from "../ui/Card";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";

/** Dừng khẩn, tạm dừng, mở lại. Dùng chung cho Tổng quan và phần Tiền giả của trang Lệnh & vị thế. */
export function ControlPanel({
  state,
  lock,
  onChanged,
}: {
  state: Status["safety"];
  lock: SafetyView["loss_lock"];
  onChanged: () => void;
}) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiErrorKind | null>(null);
  const [confirmHalt, setConfirmHalt] = useState(false);
  const [resumeOpen, setResumeOpen] = useState(false);
  const [password, setPassword] = useState("");

  async function run(action: SafetyCommand["action"], reauthPassword?: string) {
    setBusy(true);
    setError(null);
    try {
      if (reauthPassword !== undefined) await api.reauth(reauthPassword);
      await api.safetyCommand(action);
      setConfirmHalt(false);
      setResumeOpen(false);
    } catch (err) {
      setError(err instanceof ApiError ? err.kind : "server");
    } finally {
      setPassword("");
      setBusy(false);
      onChanged();
    }
  }

  function resume() {
    if (state === "HALTED") setResumeOpen(true);
    else void run("RESUME");
  }

  function submitResume(e: FormEvent) {
    e.preventDefault();
    if (password) void run("RESUME", password);
  }

  return (
    <Card title={t("control.title")} description={t("control.desc")}>
      {error && (
        <div className="banner banner--error" role="alert">
          <span className="banner__body">{t(`control.error.${error}`)}</span>
        </div>
      )}
      {lock && (
        <div className="banner banner--error" role="status">
          <span className="banner__body">
            {t(`control.lossLock.${lossLockKey(lock)}`, { at: formatShort(lock.until) })}
          </span>
        </div>
      )}
      <div className="control-actions">
        <Button
          variant="danger"
          icon={<OctagonX size={16} aria-hidden="true" />}
          disabled={busy || state === "HALTED"}
          onClick={() => setConfirmHalt(true)}
        >
          {t("control.halt")}
        </Button>
        <Button
          icon={<Pause size={16} aria-hidden="true" />}
          disabled={busy || state !== "ACTIVE"}
          onClick={() => void run("PAUSE")}
        >
          {t("control.pause")}
        </Button>
        <Button
          icon={<Play size={16} aria-hidden="true" />}
          disabled={busy || state === "ACTIVE" || lock !== null}
          onClick={resume}
        >
          {t("control.resume")}
        </Button>
      </div>
      <Dialog
        open={confirmHalt}
        title={t("control.haltTitle")}
        description={t("control.haltDesc")}
        closeLabel={t("common.close")}
        onClose={() => setConfirmHalt(false)}
        actions={
          <>
            <Button data-autofocus onClick={() => setConfirmHalt(false)}>
              {t("common.cancel")}
            </Button>
            <Button variant="danger" disabled={busy} onClick={() => void run("HALT")}>
              {t("control.haltConfirm")}
            </Button>
          </>
        }
      />
      <Dialog
        open={resumeOpen}
        title={t("control.resumeTitle")}
        description={t("control.resumeDesc")}
        closeLabel={t("common.close")}
        onClose={() => {
          setPassword("");
          setResumeOpen(false);
        }}
        actions={
          <>
            <Button data-autofocus onClick={() => setResumeOpen(false)}>
              {t("common.cancel")}
            </Button>
            <Button variant="primary" type="submit" form="resume-form" disabled={busy || !password}>
              {t("control.resumeConfirm")}
            </Button>
          </>
        }
      >
        <form id="resume-form" onSubmit={submitResume}>
          <Field
            label={t("auth.password")}
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </form>
      </Dialog>
    </Card>
  );
}
