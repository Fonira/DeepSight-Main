/**
 * Boutons « Continuer avec Apple / Google / Facebook » (connexion ET inscription).
 *
 * N'affiche que les connexions que le serveur sait traiter (GET /api/auth/providers) :
 * - Apple (iPhone) → Sign in with Apple natif (expo-apple-authentication) ;
 * - Google, Facebook → flux OAuth du serveur dans le navigateur sécurisé (PKCE).
 *
 * Règle App Store 4.8 : sur iPhone, Google et Facebook ne sont proposés que si
 * Sign in with Apple l'est aussi.
 *
 * Le compte est créé au premier passage ; le RootNavigator bascule vers les
 * onglets dès que l'utilisateur est authentifié.
 */
import React, { useCallback, useEffect, useState } from "react";
import { Alert, Platform, StyleSheet, Text, View } from "react-native";
import { Ionicons } from "@expo/vector-icons";
import * as Haptics from "expo-haptics";
import * as AppleAuthentication from "expo-apple-authentication";
import { Button } from "@/components/ui/Button";
import { useTheme } from "@/contexts/ThemeContext";
import { useAuth } from "@/contexts/AuthContext";
import { ApiError, authApi, type AuthProviders } from "@/services/api";
import { OAUTH_PROVIDER_LABELS, type OAuthProvider } from "@/services/oauth";
import { sp, borderRadius } from "@/theme/spacing";
import { fontFamily, fontSize } from "@/theme/typography";

const FACEBOOK_BLUE = "#1877F2";

interface SocialAuthButtonsProps {
  /** Désactive les boutons pendant une autre action de l'écran (formulaire e-mail). */
  disabled?: boolean;
  /** Rappelle que continuer vaut acceptation des CGU (écran d'inscription). */
  showTermsNotice?: boolean;
}

type PendingAction = OAuthProvider | "apple" | null;

export function SocialAuthButtons({
  disabled = false,
  showTermsNotice = false,
}: SocialAuthButtonsProps) {
  const { colors, isDark } = useTheme();
  const { loginWithOAuth, loginWithApple } = useAuth();
  const [providers, setProviders] = useState<AuthProviders | null>(null);
  const [appleNativeAvailable, setAppleNativeAvailable] = useState(false);
  const [pending, setPending] = useState<PendingAction>(null);

  useEffect(() => {
    let cancelled = false;
    authApi
      .getAuthProviders()
      .then((result) => {
        if (!cancelled) setProviders(result);
      })
      .catch(() => {
        // API injoignable : seul le formulaire e-mail reste proposé.
      });
    if (Platform.OS === "ios") {
      AppleAuthentication.isAvailableAsync()
        .then((available) => {
          if (!cancelled) setAppleNativeAvailable(available);
        })
        .catch(() => {
          if (!cancelled) setAppleNativeAvailable(false);
        });
    }
    return () => {
      cancelled = true;
    };
  }, []);

  const handleOAuthPress = useCallback(
    async (provider: OAuthProvider) => {
      Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light);
      setPending(provider);
      try {
        await loginWithOAuth(provider);
      } catch (error) {
        Alert.alert(
          `Connexion ${OAUTH_PROVIDER_LABELS[provider]}`,
          error instanceof Error && error.message
            ? error.message
            : "La connexion a échoué. Réessayez.",
        );
      } finally {
        setPending(null);
      }
    },
    [loginWithOAuth],
  );

  const handleApplePress = useCallback(async () => {
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light);
    setPending("apple");
    try {
      const credential = await AppleAuthentication.signInAsync({
        requestedScopes: [
          AppleAuthentication.AppleAuthenticationScope.EMAIL,
          AppleAuthentication.AppleAuthenticationScope.FULL_NAME,
        ],
      });
      if (!credential.identityToken) {
        Alert.alert(
          "Erreur Apple",
          "Apple n'a pas retourné de jeton d'identité.",
        );
        return;
      }
      const fullName = credential.fullName
        ? `${credential.fullName.givenName ?? ""} ${
            credential.fullName.familyName ?? ""
          }`.trim() || null
        : null;
      await loginWithApple({
        identityToken: credential.identityToken,
        email: credential.email ?? null,
        fullName,
      });
    } catch (error) {
      // Apple lance `ERR_REQUEST_CANCELED` quand l'utilisateur ferme la feuille.
      const code = (error as { code?: string } | null)?.code;
      if (code === "ERR_REQUEST_CANCELED") return;
      Alert.alert(
        "Erreur Apple",
        error instanceof ApiError && error.message
          ? error.message
          : "Impossible de se connecter avec Apple.",
      );
    } finally {
      setPending(null);
    }
  }, [loginWithApple]);

  if (!providers) return null;

  const showApple =
    Platform.OS === "ios" && appleNativeAvailable && providers.apple;
  // App Store 4.8 : pas de connexion tierce sur iPhone sans Sign in with Apple.
  const thirdPartyAllowed = Platform.OS !== "ios" || showApple;
  const showGoogle = providers.google && thirdPartyAllowed;
  const showFacebook = providers.facebook && thirdPartyAllowed;
  if (!showApple && !showGoogle && !showFacebook) return null;

  const busy = disabled || pending !== null;

  return (
    <View testID="social-auth-buttons">
      <View style={styles.separator}>
        <View
          style={[styles.separatorLine, { backgroundColor: colors.border }]}
        />
        <Text style={[styles.separatorText, { color: colors.textMuted }]}>
          ou
        </Text>
        <View
          style={[styles.separatorLine, { backgroundColor: colors.border }]}
        />
      </View>

      <View style={styles.buttons}>
        {showApple && (
          <View
            style={styles.appleButtonWrap}
            pointerEvents="box-none"
            testID="social-auth-apple"
          >
            <AppleAuthentication.AppleAuthenticationButton
              buttonType={
                AppleAuthentication.AppleAuthenticationButtonType.CONTINUE
              }
              buttonStyle={
                isDark
                  ? AppleAuthentication.AppleAuthenticationButtonStyle.WHITE
                  : AppleAuthentication.AppleAuthenticationButtonStyle.BLACK
              }
              cornerRadius={borderRadius.md}
              style={styles.appleButton}
              onPress={busy ? () => undefined : handleApplePress}
            />
            {busy && (
              <View
                style={[
                  styles.appleButtonOverlay,
                  { backgroundColor: colors.bgPrimary + "AA" },
                ]}
                pointerEvents="auto"
              />
            )}
          </View>
        )}

        {showGoogle && (
          <Button
            title="Continuer avec Google"
            variant="secondary"
            size="lg"
            fullWidth
            loading={pending === "google"}
            disabled={busy}
            onPress={() => handleOAuthPress("google")}
            icon={
              <Ionicons
                name="logo-google"
                size={20}
                color={colors.textPrimary}
              />
            }
          />
        )}

        {showFacebook && (
          <Button
            title="Continuer avec Facebook"
            variant="secondary"
            size="lg"
            fullWidth
            loading={pending === "facebook"}
            disabled={busy}
            onPress={() => handleOAuthPress("facebook")}
            icon={
              <Ionicons name="logo-facebook" size={20} color={FACEBOOK_BLUE} />
            }
          />
        )}
      </View>

      {showTermsNotice && (
        <Text style={[styles.termsNotice, { color: colors.textTertiary }]}>
          En continuant avec un de ces comptes, vous acceptez les conditions
          générales d'utilisation.
        </Text>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  separator: {
    flexDirection: "row",
    alignItems: "center",
    marginVertical: sp.xl,
  },
  separatorLine: {
    flex: 1,
    height: 1,
  },
  separatorText: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.sm,
    marginHorizontal: sp.lg,
  },
  buttons: {
    gap: sp.md,
  },
  termsNotice: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.xs,
    lineHeight: fontSize.xs * 1.5,
    textAlign: "center",
    marginTop: sp.md,
  },
  appleButtonWrap: {
    position: "relative",
  },
  appleButton: {
    width: "100%",
    height: 48,
  },
  appleButtonOverlay: {
    position: "absolute",
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    borderRadius: borderRadius.md,
  },
});
