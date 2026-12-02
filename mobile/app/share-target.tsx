/**
 * 🎯 Share Target — reached after a YouTube/TikTok share.
 *
 * Starts the full analysis right away with the user's saved options (mode,
 * language): Share → DeepSight → progress screen, no extra tap. Sharing a
 * video already analysed in the last 7 days costs nothing (backend cache).
 * If the analysis can't start, the screen offers: retry, the free Quick Chat,
 * the plans (quota reached), or close.
 *
 * The URL is passed as a query param by useDeepSightShareIntent, already
 * canonical (no tracking parameters).
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  View,
  Text,
  Pressable,
  ScrollView,
  StyleSheet,
  ActivityIndicator,
} from "react-native";
import { Image } from "expo-image";
import { Ionicons } from "@expo/vector-icons";
import { LinearGradient } from "expo-linear-gradient";
import { SafeAreaView } from "react-native-safe-area-context";
import { useLocalSearchParams, useRouter } from "expo-router";
import * as Haptics from "expo-haptics";

import { videoApi, ApiError } from "@/services/api";
import { useAnalysisStore } from "@/stores/analysisStore";
import { AppHeader } from "@/components/navigation/AppHeader";
import { useLaunchAnalysis } from "@/hooks/useLaunchAnalysis";
import { LaunchOptionsForm } from "@/components/analysis/LaunchOptionsForm";
import { launchDefaults, type LaunchOptions } from "@/utils/launchOptions";
import { normalizeVideoUrl } from "@/utils/urlNormalizer";
import { conversationRoute } from "@/utils/appRoutes";
import { isMetaPlatform, platformDisplay } from "@/constants/platforms";
import { getYouTubeThumbnail } from "@/utils/formatters";
import { palette } from "@/theme/colors";

// options : l'utilisateur choisit mode, langue et options avant le lancement.
type Phase = "options" | "starting" | "chat" | "error";

interface ShareError {
  title: string;
  message: string;
  canRetry: boolean;
  canChat: boolean;
  showPlans: boolean;
}

/** ApiError.detail may hold the backend's `{code, message}` object. */
function readApiError(err: unknown): {
  status: number;
  code?: string;
  message?: string;
} {
  if (!(err instanceof ApiError)) {
    return { status: -1, message: err instanceof Error ? err.message : undefined };
  }
  const detail: unknown = err.detail;
  const detailObj =
    detail && typeof detail === "object" && !Array.isArray(detail)
      ? (detail as Record<string, unknown>)
      : null;
  const code =
    typeof err.code === "string"
      ? err.code
      : typeof detailObj?.code === "string"
        ? detailObj.code
        : undefined;
  const message =
    typeof detailObj?.message === "string"
      ? detailObj.message
      : typeof err.message === "string" && !err.message.startsWith("[object")
        ? err.message
        : undefined;
  return { status: err.status, code, message };
}

function describeError(err: unknown): ShareError {
  const { status, code, message } = readApiError(err);
  if (code === "OFFLINE" || code === "NETWORK_ERROR") {
    return {
      title: "Pas de connexion",
      message: "Vérifie ta connexion internet puis réessaie.",
      canRetry: true,
      canChat: false,
      showPlans: false,
    };
  }
  if (status === 408) {
    return {
      title: "Le serveur ne répond pas",
      message: "Réessaie dans un instant.",
      canRetry: true,
      canChat: false,
      showPlans: false,
    };
  }
  if (status === 401) {
    return {
      title: "Connexion expirée",
      message: "Reconnecte-toi pour lancer l'analyse.",
      canRetry: false,
      canChat: false,
      showPlans: false,
    };
  }
  if (status === 403 && code === "EMAIL_NOT_VERIFIED") {
    return {
      title: "Adresse e-mail à confirmer",
      message:
        "Confirme ton adresse e-mail (lien reçu à l'inscription) pour lancer des analyses.",
      canRetry: true,
      canChat: false,
      showPlans: false,
    };
  }
  if (status === 429 && code !== "daily_limit_reached") {
    return {
      title: "Trop de demandes",
      message: "Patiente une minute avant de relancer une analyse.",
      canRetry: true,
      canChat: false,
      showPlans: false,
    };
  }
  if (status === 402 || status === 403 || status === 429) {
    return {
      title: "Quota d'analyses atteint",
      message:
        message ??
        "Tu peux discuter gratuitement avec la vidéo, ou passer à une offre supérieure.",
      canRetry: false,
      canChat: true,
      showPlans: true,
    };
  }
  if (status === 400) {
    return {
      title: "Vidéo non prise en charge",
      message:
        message ??
        "Ce lien ne correspond pas à une vidéo YouTube, TikTok, Instagram ou Facebook analysable.",
      canRetry: false,
      canChat: false,
      showPlans: false,
    };
  }
  return {
    title: "L'analyse n'a pas démarré",
    message: message ?? "Une erreur est survenue.",
    canRetry: true,
    canChat: true,
    showPlans: false,
  };
}

/** True once the persisted analysis options (mode, language) are loaded. */
function useAnalysisOptionsHydrated(): boolean {
  const [hydrated, setHydrated] = useState(() =>
    useAnalysisStore.persist.hasHydrated(),
  );
  useEffect(() => {
    if (hydrated) return;
    const unsubscribe = useAnalysisStore.persist.onFinishHydration(() =>
      setHydrated(true),
    );
    if (useAnalysisStore.persist.hasHydrated()) setHydrated(true);
    return unsubscribe;
  }, [hydrated]);
  return hydrated;
}

export default function ShareTargetScreen() {
  const router = useRouter();
  const { url: rawUrl } = useLocalSearchParams<{ url?: string }>();
  const video = useMemo(
    () => (typeof rawUrl === "string" ? normalizeVideoUrl(rawUrl) : null),
    [rawUrl],
  );
  const isTikTok = video?.platform === "tiktok";
  const display = platformDisplay(video?.platform);
  const platformLabel = display.label;
  const platformColor = display.color;
  // Pas de chat rapide pour Instagram et Facebook (l'API le refuse).
  const quickChatAvailable = !isMetaPlatform(video?.platform);
  const thumbnailUri =
    video && video.platform === "youtube"
      ? getYouTubeThumbnail(video.videoId, "high")
      : null;

  const launchAnalysis = useLaunchAnalysis();
  const optionsHydrated = useAnalysisOptionsHydrated();

  const [phase, setPhase] = useState<Phase>("options");
  // Options choisies : reprises si l'utilisateur relance après une erreur.
  const chosenOptions = useRef<LaunchOptions | undefined>(undefined);
  const [error, setError] = useState<ShareError | null>(null);
  const started = useRef(false);
  const closed = useRef(false);

  const startAnalysis = useCallback(async () => {
    if (!video) return;
    setPhase("starting");
    setError(null);
    try {
      // Suivie en arrière-plan : on peut revenir dans l'app vidéo, l'analyse
      // continue et une notification prévient à la fin.
      const taskId = await launchAnalysis({
        url: video.canonicalUrl,
        platform: video.platform,
        thumbnail: thumbnailUri ?? undefined,
        options: chosenOptions.current,
      });
      if (closed.current) return;
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(
        () => {},
      );
      router.replace({
        pathname: "/(tabs)/analysis/[id]",
        params: { id: taskId },
      });
    } catch (err) {
      if (closed.current) return;
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error).catch(
        () => {},
      );
      setError(describeError(err));
      setPhase("error");
    }
  }, [video, router, launchAnalysis, thumbnailUri]);

  const startQuickChat = useCallback(async () => {
    if (!video) return;
    setPhase("chat");
    const { options } = useAnalysisStore.getState();
    try {
      const result = await videoApi.quickChat(
        video.canonicalUrl,
        options.language || "fr",
      );
      if (!result?.summary_id) throw new Error("Pas de summary_id retourné.");
      if (closed.current) return;
      router.replace(conversationRoute(result.summary_id) as never);
    } catch (err) {
      if (closed.current) return;
      setError({ ...describeError(err), canChat: false });
      setPhase("error");
    }
  }, [video, router]);

  // Lien illisible : retour à l'accueil. Sinon, les options de l'analyse
  // s'affichent (préremplies avec les derniers choix) avant le lancement.
  useEffect(() => {
    if (!video) router.replace("/(tabs)");
  }, [video, router]);

  const confirmOptions = useCallback(
    (options: LaunchOptions) => {
      if (started.current) return;
      started.current = true;
      chosenOptions.current = options;
      void startAnalysis();
    },
    [startAnalysis],
  );

  const close = useCallback(() => {
    closed.current = true;
    if (router.canGoBack()) router.back();
    else router.replace("/(tabs)");
  }, [router]);

  const busy = phase === "starting" || phase === "chat";

  return (
    <SafeAreaView style={styles.root}>
      <AppHeader
        showBack
        onBack={close}
        title="Vidéo partagée"
        tintColor="#ffffff"
        safeTop={false}
      />

      {phase === "options" ? (
        <ScrollView
          contentContainerStyle={styles.optionsScroll}
          showsVerticalScrollIndicator={false}
        >
          <View style={styles.preview}>
            {thumbnailUri ? (
              <Image
                source={{ uri: thumbnailUri }}
                style={styles.thumbnail}
                contentFit="cover"
                transition={200}
              />
            ) : (
              <View style={[styles.thumbnail, styles.thumbnailFallback]}>
                <Ionicons
                  name={display.icon}
                  size={36}
                  color={platformColor}
                />
              </View>
            )}
            <View
              style={[
                styles.platformBadge,
                { backgroundColor: `${platformColor}26` },
              ]}
            >
              <Text style={[styles.platformBadgeText, { color: platformColor }]}>
                {platformLabel}
              </Text>
            </View>
          </View>
          {optionsHydrated ? (
            <LaunchOptionsForm
              dark
              initial={launchDefaults(useAnalysisStore.getState().options)}
              onConfirm={confirmOptions}
              onCancel={close}
            />
          ) : (
            <ActivityIndicator color="#ffffff" />
          )}
        </ScrollView>
      ) : (
        <>
          <View style={styles.preview}>
            {thumbnailUri ? (
              <Image
                source={{ uri: thumbnailUri }}
                style={styles.thumbnail}
                contentFit="cover"
                transition={200}
              />
            ) : (
              <View style={[styles.thumbnail, styles.thumbnailFallback]}>
                <Ionicons
                  name={display.icon}
                  size={36}
                  color={platformColor}
                />
              </View>
            )}
            <View
              style={[
                styles.platformBadge,
                { backgroundColor: `${platformColor}26` },
              ]}
            >
              <Text style={[styles.platformBadgeText, { color: platformColor }]}>
                {platformLabel}
              </Text>
            </View>
          </View>

      {busy ? (
        <View style={styles.status} accessibilityLiveRegion="polite">
          <ActivityIndicator color="#ffffff" />
          <Text style={styles.statusTitle}>
            {phase === "chat"
              ? "Préparation de la discussion…"
              : "Lancement de l'analyse…"}
          </Text>
          <Text style={styles.statusSub}>
            Tu peux revenir sur {platformLabel} : l'analyse continue en
            arrière-plan et t'attendra dans ta bibliothèque.
          </Text>
        </View>
      ) : (
        error && (
          <View style={styles.errorBox} accessibilityLiveRegion="polite">
            <Text style={styles.errorTitle}>{error.title}</Text>
            <Text style={styles.errorMessage}>{error.message}</Text>

            {error.canRetry && (
              <Pressable
                onPress={() => void startAnalysis()}
                style={({ pressed }) => [styles.cta, pressed && styles.ctaPressed]}
                accessibilityRole="button"
                accessibilityLabel="Relancer l'analyse"
              >
                <LinearGradient
                  colors={[palette.indigo, palette.violet]}
                  start={{ x: 0, y: 0 }}
                  end={{ x: 1, y: 1 }}
                  style={styles.ctaContent}
                >
                  <Ionicons name="refresh" size={20} color="#ffffff" />
                  <Text style={styles.ctaTitle}>Réessayer</Text>
                </LinearGradient>
              </Pressable>
            )}

            {error.canChat && quickChatAvailable && (
              <Pressable
                onPress={() => void startQuickChat()}
                style={({ pressed }) => [
                  styles.cta,
                  styles.ctaSecondary,
                  pressed && styles.ctaPressed,
                ]}
                accessibilityRole="button"
                accessibilityLabel="Discuter avec la vidéo gratuitement"
              >
                <View style={styles.ctaContent}>
                  <Ionicons name="chatbubbles" size={20} color="#ffffff" />
                  <Text style={styles.ctaTitle}>Discuter gratuitement</Text>
                </View>
              </Pressable>
            )}

            {error.showPlans && (
              <Pressable
                onPress={() => router.push("/(tabs)/subscription" as never)}
                style={({ pressed }) => [
                  styles.cta,
                  styles.ctaSecondary,
                  pressed && styles.ctaPressed,
                ]}
                accessibilityRole="button"
                accessibilityLabel="Voir les offres"
              >
                <View style={styles.ctaContent}>
                  <Ionicons name="sparkles" size={20} color="#ffffff" />
                  <Text style={styles.ctaTitle}>Voir les offres</Text>
                </View>
              </Pressable>
            )}

            <Pressable
              onPress={close}
              style={styles.cancel}
              accessibilityRole="button"
              accessibilityLabel="Fermer"
            >
              <Text style={styles.cancelText}>Fermer</Text>
            </Pressable>
          </View>
        )
      )}
        </>
      )}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  root: {
    flex: 1,
    backgroundColor: "#0a0a0b",
    paddingHorizontal: 20,
  },
  header: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingVertical: 12,
  },
  closeBtn: {
    width: 36,
    height: 36,
    borderRadius: 18,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: "rgba(255,255,255,0.05)",
  },
  title: {
    color: "#ffffff",
    fontSize: 16,
    fontWeight: "600",
  },
  optionsScroll: {
    paddingHorizontal: 20,
    paddingBottom: 32,
    gap: 16,
  },
  preview: {
    marginTop: 16,
    alignItems: "center",
    backgroundColor: "rgba(255,255,255,0.04)",
    borderRadius: 16,
    borderWidth: 1,
    borderColor: "rgba(255,255,255,0.08)",
    padding: 16,
    gap: 12,
  },
  thumbnail: {
    width: "100%",
    aspectRatio: 16 / 9,
    borderRadius: 12,
    backgroundColor: "#1c1c1f",
  },
  thumbnailFallback: {
    alignItems: "center",
    justifyContent: "center",
  },
  platformBadge: {
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: 999,
    alignSelf: "center",
  },
  platformBadgeText: {
    fontSize: 12,
    fontWeight: "600",
  },
  status: {
    marginTop: 32,
    alignItems: "center",
    gap: 10,
    paddingHorizontal: 12,
  },
  statusTitle: {
    color: "#ffffff",
    fontSize: 17,
    fontWeight: "600",
    textAlign: "center",
  },
  statusSub: {
    color: "rgba(255,255,255,0.6)",
    fontSize: 13,
    textAlign: "center",
    lineHeight: 18,
  },
  errorBox: {
    marginTop: 28,
  },
  errorTitle: {
    color: "#ffffff",
    fontSize: 18,
    fontWeight: "600",
    textAlign: "center",
    marginBottom: 6,
  },
  errorMessage: {
    color: "rgba(255,255,255,0.7)",
    fontSize: 14,
    textAlign: "center",
    lineHeight: 20,
    marginBottom: 20,
  },
  cta: {
    borderRadius: 16,
    overflow: "hidden",
    marginBottom: 12,
  },
  ctaSecondary: {
    backgroundColor: "#1c1c1f",
    borderWidth: 1,
    borderColor: "rgba(255,255,255,0.08)",
  },
  ctaPressed: {
    opacity: 0.85,
    transform: [{ scale: 0.99 }],
  },
  ctaContent: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    gap: 10,
    paddingVertical: 16,
    paddingHorizontal: 16,
  },
  ctaTitle: {
    color: "#ffffff",
    fontSize: 16,
    fontWeight: "600",
  },
  cancel: {
    alignItems: "center",
    paddingVertical: 16,
    marginTop: 4,
  },
  cancelText: {
    color: "#9ca3af",
    fontSize: 14,
    fontWeight: "500",
  },
});
