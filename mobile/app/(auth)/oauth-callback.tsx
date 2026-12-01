/**
 * Cible du lien deepsight://oauth-callback (retour de Google / Facebook).
 *
 * Sur iPhone, le navigateur d'authentification capture ce lien lui-même. Sur
 * Android, le lien passe aussi par le routeur : cet écran évite la page
 * « introuvable » pendant que SocialAuthButtons finalise la connexion. Une fois
 * connecté, le RootNavigator bascule sur les onglets ; sinon (erreur,
 * annulation) on revient à l'écran précédent.
 */
import React, { useEffect } from "react";
import { ActivityIndicator, StyleSheet, View } from "react-native";
import { useLocalSearchParams, useRouter } from "expo-router";
import { useAuth } from "@/contexts/AuthContext";
import { useTheme } from "@/contexts/ThemeContext";

const FALLBACK_DELAY_MS = 4000;

export default function OAuthCallbackScreen() {
  const router = useRouter();
  const { colors } = useTheme();
  const { isAuthenticated } = useAuth();
  const { error } = useLocalSearchParams<{ error?: string }>();

  useEffect(() => {
    if (isAuthenticated) return;
    const timer = setTimeout(
      () => {
        if (router.canGoBack()) {
          router.back();
        } else {
          router.replace("/(auth)/login");
        }
      },
      error ? 0 : FALLBACK_DELAY_MS,
    );
    return () => clearTimeout(timer);
  }, [isAuthenticated, error, router]);

  return (
    <View style={[styles.container, { backgroundColor: colors.bgPrimary }]}>
      <ActivityIndicator size="large" color={colors.textPrimary} />
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
  },
});
