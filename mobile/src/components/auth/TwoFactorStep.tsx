/**
 * Étape 2 de la connexion quand le compte a la double authentification :
 * code à 6 chiffres de l'application d'authentification, ou code de secours.
 * La 2FA s'active depuis le site (Mon compte → Sécurité).
 */

import React, { useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { useTheme } from "@/contexts/ThemeContext";
import { ApiError } from "@/services/api";
import { palette } from "@/theme/colors";
import { sp } from "@/theme/spacing";
import { fontSize, textStyles } from "@/theme/typography";

interface TwoFactorStepProps {
  onSubmit: (code: string) => Promise<void>;
  onCancel: () => void;
}

export function twoFactorErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === "mfa_expired") {
      return "La vérification a expiré. Reconnectez-vous.";
    }
    if (error.code === "2fa_locked" || error.status === 429) {
      return "Trop de codes incorrects. Réessayez dans quelques minutes.";
    }
    if (error.code === "2fa_invalid_code") {
      return "Code incorrect. Vérifiez l'heure de votre téléphone et réessayez.";
    }
    return error.message || "La vérification a échoué.";
  }
  return "Impossible de vérifier le code. Vérifiez votre connexion internet.";
}

export function TwoFactorStep({ onSubmit, onCancel }: TwoFactorStepProps) {
  const { colors } = useTheme();
  const [code, setCode] = useState("");
  const [useRecovery, setUseRecovery] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | undefined>(undefined);

  const ready = useRecovery
    ? code.replace(/[^a-z0-9]/gi, "").length === 10
    : code.length === 6;

  const submit = async () => {
    if (!ready || loading) return;
    setLoading(true);
    setError(undefined);
    try {
      await onSubmit(code);
    } catch (err) {
      setError(twoFactorErrorMessage(err));
      setCode("");
    } finally {
      setLoading(false);
    }
  };

  return (
    <View style={styles.container} testID="two-factor-step">
      <Text style={[styles.title, { color: colors.textPrimary }]}>
        Double authentification
      </Text>
      <Text style={[styles.subtitle, { color: colors.textSecondary }]}>
        {useRecovery
          ? "Saisissez un de vos codes de secours (xxxxx-xxxxx)."
          : "Saisissez le code à 6 chiffres de votre application d'authentification."}
      </Text>

      <Input
        label={useRecovery ? "Code de secours" : "Code de vérification"}
        placeholder={useRecovery ? "xxxxx-xxxxx" : "000000"}
        value={code}
        onChangeText={(value) =>
          setCode(
            useRecovery
              ? value.slice(0, 11)
              : value.replace(/\D/g, "").slice(0, 6),
          )
        }
        error={error}
        leftIcon="shield-checkmark-outline"
        keyboardType={useRecovery ? "default" : "number-pad"}
        textContentType="oneTimeCode"
        autoComplete="one-time-code"
        autoCapitalize="none"
        autoFocus
        returnKeyType="done"
        onSubmitEditing={submit}
        accessibilityLabel="Code de vérification"
      />

      <Button
        title="Vérifier"
        variant="primary"
        size="lg"
        fullWidth
        loading={loading}
        disabled={loading || !ready}
        onPress={submit}
      />

      <Pressable
        onPress={() => {
          setUseRecovery((value) => !value);
          setCode("");
          setError(undefined);
        }}
        style={styles.link}
        hitSlop={8}
      >
        <Text style={[styles.linkText, { color: palette.indigo }]}>
          {useRecovery
            ? "Utiliser le code de l'application"
            : "Utiliser un code de secours"}
        </Text>
      </Pressable>

      <Pressable onPress={onCancel} style={styles.link} hitSlop={8}>
        <Text style={[styles.linkText, { color: colors.textTertiary }]}>
          Retour
        </Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    gap: sp.md,
  },
  title: {
    ...textStyles.headingMd,
  },
  subtitle: {
    fontSize: fontSize.sm,
    marginBottom: sp.sm,
  },
  link: {
    alignSelf: "center",
    paddingVertical: sp.xs,
  },
  linkText: {
    fontSize: fontSize.sm,
  },
});

export default TwoFactorStep;
