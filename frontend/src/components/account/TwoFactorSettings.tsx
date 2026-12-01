/**
 * Double authentification (TOTP) — section Sécurité de « Mon compte ».
 *
 * Activation : QR code (ou clé à saisir) dans une application
 * d'authentification, confirmation par un premier code, puis affichage
 * unique des 8 codes de secours. L'activation ferme les sessions ouvertes sur
 * les autres appareils (mobile, extension) : il faudra s'y reconnecter.
 */

import React, { useCallback, useEffect, useState } from "react";
import { QRCodeSVG } from "qrcode.react";
import { Copy, Download, ShieldCheck, ShieldOff } from "lucide-react";
import {
  ApiError,
  twoFactorApi,
  type TwoFactorSetup,
  type TwoFactorStatus,
} from "../../services/api";
import { DeepSightSpinnerMicro } from "../ui/DeepSightSpinner";

interface TwoFactorSettingsProps {
  language: string;
}

type Step = "idle" | "setup" | "codes" | "disable";

function readableError(error: unknown, fr: boolean): string {
  if (error instanceof ApiError) {
    const detail = error.data?.detail as Record<string, unknown> | undefined;
    const code = typeof detail?.code === "string" ? detail.code : undefined;
    if (code === "2fa_invalid_code") {
      return fr
        ? "Code incorrect. Vérifiez l'heure de votre téléphone et réessayez."
        : "Wrong code. Check your phone's clock and try again.";
    }
    if (code === "2fa_setup_expired") {
      return fr
        ? "La configuration a expiré : recommencez."
        : "Setup expired: please start again.";
    }
    if (code === "2fa_locked" || error.status === 429) {
      return fr
        ? "Trop de codes incorrects. Réessayez dans quelques minutes."
        : "Too many wrong codes. Try again in a few minutes.";
    }
    return error.message;
  }
  return fr ? "Une erreur est survenue." : "Something went wrong.";
}

function groupSecret(secret: string): string {
  return secret.replace(/(.{4})/g, "$1 ").trim();
}

export const TwoFactorSettings: React.FC<TwoFactorSettingsProps> = ({
  language,
}) => {
  const fr = language === "fr";
  const [status, setStatus] = useState<TwoFactorStatus | null>(null);
  const [step, setStep] = useState<Step>("idle");
  const [setup, setSetup] = useState<TwoFactorSetup | null>(null);
  const [recoveryCodes, setRecoveryCodes] = useState<string[]>([]);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const loadStatus = useCallback(async () => {
    try {
      setStatus(await twoFactorApi.getStatus());
    } catch {
      setStatus(null);
    }
  }, []);

  useEffect(() => {
    void loadStatus();
  }, [loadStatus]);

  const reset = () => {
    setStep("idle");
    setSetup(null);
    setCode("");
    setError(null);
  };

  const startSetup = async () => {
    setBusy(true);
    setError(null);
    try {
      setSetup(await twoFactorApi.setup());
      setStep("setup");
    } catch (err) {
      setError(readableError(err, fr));
    } finally {
      setBusy(false);
    }
  };

  const confirmSetup = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!setup || code.length !== 6) return;
    setBusy(true);
    setError(null);
    try {
      const result = await twoFactorApi.enable(setup.setup_token, code);
      setRecoveryCodes(result.recovery_codes);
      setSetup(null);
      setCode("");
      setStep("codes");
      await loadStatus();
    } catch (err) {
      setError(readableError(err, fr));
      setCode("");
    } finally {
      setBusy(false);
    }
  };

  const confirmDisable = async (e: React.FormEvent) => {
    e.preventDefault();
    if (code.length < 6) return;
    setBusy(true);
    setError(null);
    try {
      setStatus(await twoFactorApi.disable(code));
      reset();
    } catch (err) {
      setError(readableError(err, fr));
      setCode("");
    } finally {
      setBusy(false);
    }
  };

  const recoveryText = () =>
    [
      fr
        ? "DeepSight — codes de secours de la double authentification"
        : "DeepSight — two-factor recovery codes",
      fr
        ? "Chaque code ne sert qu'une fois."
        : "Each code can be used once.",
      "",
      ...recoveryCodes,
      "",
    ].join("\n");

  const copyCodes = async () => {
    try {
      await navigator.clipboard.writeText(recoveryText());
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      /* presse-papiers refusé : le téléchargement reste possible */
    }
  };

  const downloadCodes = () => {
    const url = URL.createObjectURL(
      new Blob([recoveryText()], { type: "text/plain;charset=utf-8" }),
    );
    const link = document.createElement("a");
    link.href = url;
    link.download = "deepsight-codes-de-secours.txt";
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  };

  const enabled = status?.enabled === true;

  return (
    <div className="p-4 rounded-lg bg-bg-tertiary border border-border-subtle space-y-4">
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          {enabled ? (
            <ShieldCheck className="w-5 h-5 text-accent-success" />
          ) : (
            <ShieldOff className="w-5 h-5 text-text-tertiary" />
          )}
          <div>
            <p className="font-medium text-text-primary">
              {fr ? "Double authentification" : "Two-factor authentication"}
            </p>
            <p className="text-sm text-text-tertiary">
              {status === null
                ? fr
                  ? "État indisponible"
                  : "Status unavailable"
                : enabled
                  ? fr
                    ? `Activée — ${status.recovery_codes_remaining} code(s) de secours restant(s)`
                    : `On — ${status.recovery_codes_remaining} recovery code(s) left`
                  : fr
                    ? "Désactivée — un code à 6 chiffres sera demandé à chaque connexion"
                    : "Off — a 6-digit code will be asked at each sign-in"}
            </p>
          </div>
        </div>
        {status !== null && step === "idle" && (
          <button
            type="button"
            onClick={
              enabled
                ? () => {
                    setStep("disable");
                    setError(null);
                  }
                : startSetup
            }
            disabled={busy}
            className={`btn ${enabled ? "btn-secondary" : "btn-primary"} py-2 px-3 text-sm flex-shrink-0`}
          >
            {busy ? (
              <DeepSightSpinnerMicro />
            ) : enabled ? (
              fr ? "Désactiver" : "Turn off"
            ) : fr ? (
              "Activer"
            ) : (
              "Turn on"
            )}
          </button>
        )}
      </div>

      {error && (
        <div
          role="alert"
          className="p-3 rounded-md bg-error-muted border border-error/20 text-sm text-text-primary"
        >
          {error}
        </div>
      )}

      {step === "setup" && setup && (
        <form onSubmit={confirmSetup} className="space-y-4">
          <ol className="text-sm text-text-secondary space-y-1 list-decimal list-inside">
            <li>
              {fr
                ? "Scannez ce QR code avec Google Authenticator, 1Password, Authy…"
                : "Scan this QR code with Google Authenticator, 1Password, Authy…"}
            </li>
            <li>
              {fr
                ? "Saisissez le code à 6 chiffres affiché par l'application."
                : "Enter the 6-digit code shown by the app."}
            </li>
          </ol>
          <div className="flex flex-col sm:flex-row items-center gap-4">
            <div className="p-3 bg-white rounded-lg">
              <QRCodeSVG
                value={setup.otpauth_uri}
                size={168}
                level="M"
                aria-label={fr ? "QR code de configuration" : "Setup QR code"}
              />
            </div>
            <div className="text-sm text-text-tertiary break-all">
              <p className="mb-1">
                {fr
                  ? "Ou saisissez cette clé à la main :"
                  : "Or type this key manually:"}
              </p>
              <code className="font-mono text-text-primary">
                {groupSecret(setup.secret)}
              </code>
            </div>
          </div>
          <input
            type="text"
            inputMode="numeric"
            autoComplete="one-time-code"
            aria-label={fr ? "Code à 6 chiffres" : "6-digit code"}
            value={code}
            onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))}
            placeholder="000000"
            className="input text-center text-lg tracking-[0.3em] font-mono"
            disabled={busy}
            autoFocus
          />
          <div className="flex gap-2">
            <button
              type="submit"
              disabled={busy || code.length !== 6}
              className="btn btn-primary py-2 px-4 text-sm"
            >
              {busy ? <DeepSightSpinnerMicro onLight /> : fr ? "Confirmer" : "Confirm"}
            </button>
            <button type="button" onClick={reset} className="btn btn-secondary py-2 px-4 text-sm">
              {fr ? "Annuler" : "Cancel"}
            </button>
          </div>
        </form>
      )}

      {step === "codes" && (
        <div className="space-y-3">
          <p className="text-sm text-text-secondary">
            {fr
              ? "Double authentification activée. Gardez ces codes de secours en lieu sûr : chacun permet une connexion si vous perdez votre téléphone, et ils ne seront plus affichés. Vos autres appareils (mobile, extension) ont été déconnectés."
              : "Two-factor authentication is on. Keep these recovery codes somewhere safe: each one lets you sign in once if you lose your phone, and they won't be shown again. Your other devices (mobile, extension) were signed out."}
          </p>
          <ul className="grid grid-cols-2 gap-2 font-mono text-sm text-text-primary">
            {recoveryCodes.map((recovery) => (
              <li key={recovery} className="px-3 py-2 rounded bg-bg-primary border border-border-subtle text-center">
                {recovery}
              </li>
            ))}
          </ul>
          <div className="flex flex-wrap gap-2">
            <button type="button" onClick={copyCodes} className="btn btn-secondary py-2 px-3 text-sm flex items-center gap-1.5">
              <Copy className="w-4 h-4" />
              {copied ? (fr ? "Copiés" : "Copied") : fr ? "Copier" : "Copy"}
            </button>
            <button type="button" onClick={downloadCodes} className="btn btn-secondary py-2 px-3 text-sm flex items-center gap-1.5">
              <Download className="w-4 h-4" />
              {fr ? "Télécharger" : "Download"}
            </button>
            <button
              type="button"
              onClick={() => {
                setRecoveryCodes([]);
                reset();
              }}
              className="btn btn-primary py-2 px-3 text-sm"
            >
              {fr ? "J'ai noté mes codes" : "I saved my codes"}
            </button>
          </div>
        </div>
      )}

      {step === "disable" && (
        <form onSubmit={confirmDisable} className="space-y-3">
          <p className="text-sm text-text-secondary">
            {fr
              ? "Pour désactiver, saisissez un code de l'application ou un code de secours."
              : "To turn it off, enter an app code or a recovery code."}
          </p>
          <input
            type="text"
            autoComplete="one-time-code"
            aria-label={fr ? "Code de vérification" : "Verification code"}
            value={code}
            onChange={(e) => setCode(e.target.value.slice(0, 11))}
            placeholder="000000"
            className="input text-center font-mono"
            disabled={busy}
            autoFocus
          />
          <div className="flex gap-2">
            <button
              type="submit"
              disabled={busy || code.length < 6}
              className="btn btn-primary py-2 px-4 text-sm"
            >
              {busy ? <DeepSightSpinnerMicro onLight /> : fr ? "Désactiver" : "Turn off"}
            </button>
            <button type="button" onClick={reset} className="btn btn-secondary py-2 px-4 text-sm">
              {fr ? "Annuler" : "Cancel"}
            </button>
          </div>
        </form>
      )}
    </div>
  );
};

export default TwoFactorSettings;
