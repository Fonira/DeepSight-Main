/**
 * Étape 2 de la connexion quand le compte a la double authentification :
 * code à 6 chiffres de l'application d'authentification, ou code de secours.
 *
 * Utilisé par la page de connexion (mot de passe) et au retour de Google /
 * Facebook (`/login?mfa_token=…`).
 */

import React, { useState } from "react";
import { ArrowLeft, KeyRound, ShieldCheck } from "lucide-react";
import { ApiError, authApi } from "../../services/api";
import { DeepSightSpinnerMicro } from "../ui/DeepSightSpinner";

interface TwoFactorChallengeProps {
  mfaToken: string;
  language: string;
  /** Appelé une fois les jetons stockés (charger le profil, rediriger). */
  onVerified: () => Promise<void> | void;
  /** Retour au formulaire de connexion. */
  onCancel: () => void;
}

function errorMessage(error: unknown, fr: boolean): string {
  if (error instanceof ApiError) {
    const detail = error.data?.detail as Record<string, unknown> | undefined;
    const code = typeof detail?.code === "string" ? detail.code : undefined;
    if (code === "mfa_expired") {
      return fr
        ? "La vérification a expiré. Reconnectez-vous."
        : "Verification expired. Please sign in again.";
    }
    if (code === "2fa_locked" || error.status === 429) {
      return fr
        ? "Trop de codes incorrects. Réessayez dans quelques minutes."
        : "Too many wrong codes. Try again in a few minutes.";
    }
    if (code === "2fa_invalid_code") {
      return fr
        ? "Code incorrect. Vérifiez l'heure de votre téléphone et réessayez."
        : "Wrong code. Check your phone's clock and try again.";
    }
    return error.message;
  }
  return fr ? "La vérification a échoué." : "Verification failed.";
}

export const TwoFactorChallenge: React.FC<TwoFactorChallengeProps> = ({
  mfaToken,
  language,
  onVerified,
  onCancel,
}) => {
  const fr = language === "fr";
  const [code, setCode] = useState("");
  const [useRecovery, setUseRecovery] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const ready = useRecovery
    ? code.replace(/[^a-z0-9]/gi, "").length === 10
    : code.length === 6;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!ready || loading) return;
    setLoading(true);
    setError(null);
    try {
      await authApi.verifyTwoFactor(mfaToken, code);
      await onVerified();
    } catch (err) {
      setError(errorMessage(err, fr));
      setCode("");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-5">
      <div className="text-center p-5 bg-bg-secondary rounded-lg border border-border-subtle">
        <div className="w-10 h-10 rounded-full bg-accent-primary-muted flex items-center justify-center mx-auto mb-3">
          {useRecovery ? (
            <KeyRound className="w-5 h-5 text-accent-primary" />
          ) : (
            <ShieldCheck className="w-5 h-5 text-accent-primary" />
          )}
        </div>
        <h3 className="font-semibold text-sm mb-1">
          {fr ? "Double authentification" : "Two-factor authentication"}
        </h3>
        <p className="text-text-tertiary text-xs">
          {useRecovery
            ? fr
              ? "Saisissez un de vos codes de secours (xxxxx-xxxxx)."
              : "Enter one of your recovery codes (xxxxx-xxxxx)."
            : fr
              ? "Saisissez le code à 6 chiffres de votre application d'authentification."
              : "Enter the 6-digit code from your authenticator app."}
        </p>
      </div>

      {error && (
        <div
          role="alert"
          className="p-3 rounded-md bg-error-muted border border-error/20 text-sm text-text-primary"
        >
          {error}
        </div>
      )}

      <form onSubmit={handleSubmit} className="space-y-4">
        <input
          type="text"
          inputMode={useRecovery ? "text" : "numeric"}
          autoComplete="one-time-code"
          aria-label={fr ? "Code de vérification" : "Verification code"}
          value={code}
          onChange={(e) =>
            setCode(
              useRecovery
                ? e.target.value.slice(0, 11)
                : e.target.value.replace(/\D/g, "").slice(0, 6),
            )
          }
          placeholder={useRecovery ? "xxxxx-xxxxx" : "000000"}
          className="input text-center text-lg tracking-[0.3em] font-mono"
          disabled={loading}
          autoFocus
        />
        <button
          type="submit"
          disabled={loading || !ready}
          className="w-full btn btn-primary py-2.5"
        >
          {loading ? (
            <DeepSightSpinnerMicro onLight />
          ) : fr ? (
            "Vérifier"
          ) : (
            "Verify"
          )}
        </button>
      </form>

      <button
        type="button"
        onClick={() => {
          setUseRecovery((value) => !value);
          setCode("");
          setError(null);
        }}
        className="w-full text-xs text-text-tertiary hover:text-text-primary transition-colors"
      >
        {useRecovery
          ? fr
            ? "Utiliser le code de l'application"
            : "Use the authenticator code"
          : fr
            ? "Utiliser un code de secours"
            : "Use a recovery code"}
      </button>

      <button
        type="button"
        onClick={onCancel}
        className="w-full flex items-center justify-center gap-1.5 text-xs text-text-tertiary hover:text-text-primary transition-colors"
      >
        <ArrowLeft className="w-3.5 h-3.5" />
        {fr ? "Retour" : "Back"}
      </button>
    </div>
  );
};

export default TwoFactorChallenge;
