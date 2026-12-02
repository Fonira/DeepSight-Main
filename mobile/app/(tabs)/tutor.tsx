/**
 * mobile/app/(tabs)/tutor.tsx — onglet Tuteur.
 *
 * Réunit les révisions (flashcards, quiz) et le Tuteur (dialogue écrit sur
 * une vidéo, appel vocal sur toutes les analyses). Remplace les onglets
 * Étude et Hub.
 */

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { View, Text, Pressable, StyleSheet, Alert } from "react-native";
import { FlashList } from "@shopify/flash-list";
import { Ionicons } from "@expo/vector-icons";
import { useRouter } from "expo-router";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import * as Haptics from "expo-haptics";

import { useTheme } from "@/contexts/ThemeContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { useAuth } from "@/contexts/AuthContext";
import { useVoiceChatGate } from "@/contexts/PlanContext";
import { useTabBarFootprint } from "@/hooks/useTabBarFootprint";
import { useIsOffline } from "@/hooks/useNetworkStatus";
import { useStudyStore } from "@/stores/studyStore";
import { historyApi } from "@/services/api";
import { OfflineCache, CachePriority } from "@/services/OfflineCache";
import { normalizePlanId } from "@/config/planPrivileges";
import { StatsCard } from "@/components/study/StatsCard";
import { TutorVideoRow } from "@/components/tutor/TutorVideoRow";
import { DeepSightSpinner } from "@/components/ui/DeepSightSpinner";
import {
  conversationRoute,
  reviseRoute,
  type ReviseMode,
} from "@/utils/appRoutes";
import {
  averageQuizScore,
  hasIncompleteDeck,
  progressLabel,
} from "@/utils/studyProgress";
import type { AnalysisSummary } from "@/types";
import { sp, borderRadius } from "@/theme/spacing";
import { fontFamily, fontSize, textStyles } from "@/theme/typography";
import { palette } from "@/theme/colors";

const CACHE_KEY = "study_summaries";
const HISTORY_PAGE_SIZE = 50;

export default function TutorScreen() {
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const tabBarFootprint = useTabBarFootprint();
  const { colors } = useTheme();
  const { tr } = useLanguage();
  const { user } = useAuth();
  const isOffline = useIsOffline();
  const voiceGate = useVoiceChatGate();
  const progress = useStudyStore((s) => s.progress);
  const stats = useStudyStore((s) => s.stats);

  const [summaries, setSummaries] = useState<AnalysisSummary[]>([]);
  const [loading, setLoading] = useState(true);

  const dialogueLocked =
    normalizePlanId(user?.plan) === "free" && !Boolean(user?.is_admin);

  // Vidéos analysées (hors ligne : cache de 7 jours, comme l'ancien onglet Étude).
  useEffect(() => {
    let mounted = true;
    (async () => {
      if (isOffline) {
        const cached = await OfflineCache.get<AnalysisSummary[]>(CACHE_KEY);
        if (mounted) {
          if (cached) setSummaries(cached);
          setLoading(false);
        }
        return;
      }
      try {
        const response = await historyApi.getHistory(1, HISTORY_PAGE_SIZE);
        if (mounted) setSummaries(response.items);
        await OfflineCache.set(CACHE_KEY, response.items, {
          priority: CachePriority.HIGH,
          ttlMinutes: 7 * 24 * 60,
          tags: ["study"],
        });
      } catch {
        const cached = await OfflineCache.get<AnalysisSummary[]>(CACHE_KEY);
        if (mounted && cached) setSummaries(cached);
      } finally {
        if (mounted) setLoading(false);
      }
    })();
    return () => {
      mounted = false;
    };
  }, [isOffline]);

  const averageScore = useMemo(() => averageQuizScore(progress), [progress]);
  const lastIncomplete = useMemo(
    () => summaries.find((s) => hasIncompleteDeck(progress[s.id])),
    [summaries, progress],
  );

  const openRevise = useCallback(
    (id: string) => {
      router.push(reviseRoute(id) as never);
    },
    [router],
  );

  const openExercise = useCallback(
    (id: string, mode: ReviseMode) => {
      Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light).catch(() => {});
      router.push(reviseRoute(id, mode) as never);
    },
    [router],
  );

  const handleTalkToTutor = useCallback(() => {
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium).catch(() => {});
    if (voiceGate.requiresUpgrade) {
      Alert.alert(
        tr("Tuteur vocal", "Voice tutor"),
        tr(
          "L'appel avec le Tuteur est inclus dans les offres Pro et Expert.",
          "Calling the Tutor is included in the Pro and Expert plans.",
        ),
        [
          { text: tr("Plus tard", "Later"), style: "cancel" },
          {
            text: tr("Voir les offres", "See plans"),
            onPress: () => router.push("/(tabs)/subscription" as never),
          },
        ],
      );
      return;
    }
    router.push(
      conversationRoute(null, {
        agent: "knowledge_tutor",
        mode: "call",
        title: tr("Tuteur", "Tutor"),
      }) as never,
    );
  }, [voiceGate.requiresUpgrade, router, tr]);

  const labels = useMemo(
    () => ({
      flashcards: tr("Flashcards", "Flashcards"),
      quiz: tr("Quiz", "Quiz"),
      dialogue: tr("Dialogue", "Dialogue"),
    }),
    [tr],
  );

  const renderItem = useCallback(
    ({ item }: { item: AnalysisSummary }) => (
      <TutorVideoRow
        id={item.id}
        title={item.title || tr("Sans titre", "Untitled")}
        thumbnail={item.thumbnail}
        progressText={progressLabel(progress[item.id], tr)}
        dialogueLocked={dialogueLocked}
        labels={labels}
        onOpen={openRevise}
        onExercise={openExercise}
      />
    ),
    [progress, tr, dialogueLocked, labels, openRevise, openExercise],
  );

  const header = (
    <View style={styles.headerBlock}>
      <Text style={[styles.title, { color: colors.textPrimary }]}>
        {tr("Tuteur", "Tutor")}
      </Text>
      <Text style={[styles.subtitle, { color: colors.textTertiary }]}>
        {tr(
          "Révise tes vidéos et approfondis avec le Tuteur.",
          "Revise your videos and go deeper with the Tutor.",
        )}
      </Text>

      <View style={styles.block}>
        <StatsCard stats={stats} averageScore={averageScore} />
      </View>

      {voiceGate.available ? (
        <Pressable
          onPress={handleTalkToTutor}
          style={({ pressed }) => [
            styles.voiceCard,
            {
              backgroundColor: palette.gold + "14",
              borderColor: palette.gold + "55",
              opacity: pressed ? 0.85 : 1,
            },
          ]}
          accessibilityRole="button"
          accessibilityLabel={tr("Parler au Tuteur", "Talk to the Tutor")}
          testID="tutor-voice-card"
        >
          <View style={[styles.voiceIcon, { backgroundColor: palette.gold }]}>
            <Ionicons name="mic" size={20} color="#ffffff" />
          </View>
          <View style={styles.voiceText}>
            <Text style={[styles.voiceTitle, { color: colors.textPrimary }]}>
              {tr("Parler au Tuteur", "Talk to the Tutor")}
            </Text>
            <Text
              style={[styles.voiceSubtitle, { color: colors.textSecondary }]}
            >
              {tr(
                "Il connaît toutes tes analyses et te fait réviser à l'oral.",
                "It knows all your analyses and quizzes you out loud.",
              )}
            </Text>
          </View>
          {voiceGate.requiresUpgrade ? (
            <Ionicons name="lock-closed" size={18} color={palette.gold} />
          ) : (
            <Ionicons name="chevron-forward" size={18} color={palette.gold} />
          )}
        </Pressable>
      ) : null}

      {lastIncomplete ? (
        <View style={styles.block}>
          <Text style={[styles.sectionTitle, { color: colors.textPrimary }]}>
            {tr("Reprendre", "Continue")}
          </Text>
          <Pressable
            onPress={() => openExercise(lastIncomplete.id, "flashcards")}
            style={[
              styles.resumeCard,
              {
                backgroundColor: colors.bgElevated,
                borderColor: colors.border,
              },
            ]}
            accessibilityRole="button"
            accessibilityLabel={tr(
              "Reprendre les flashcards",
              "Continue the flashcards",
            )}
          >
            <Ionicons
              name="play-circle"
              size={26}
              color={colors.accentPrimary}
            />
            <View style={styles.resumeInfo}>
              <Text
                style={[styles.resumeTitle, { color: colors.textPrimary }]}
                numberOfLines={1}
              >
                {lastIncomplete.title}
              </Text>
              <Text
                style={[styles.resumeSubtitle, { color: colors.textTertiary }]}
              >
                {progressLabel(progress[lastIncomplete.id], tr)}
              </Text>
            </View>
          </Pressable>
        </View>
      ) : null}

      {summaries.length > 0 ? (
        <Text style={[styles.sectionTitle, { color: colors.textPrimary }]}>
          {tr("Tes vidéos", "Your videos")}
        </Text>
      ) : null}
    </View>
  );

  const empty = loading ? (
    <View style={styles.loading}>
      <DeepSightSpinner
        size="sm"
        speed="normal"
        label={tr("Chargement…", "Loading…")}
      />
    </View>
  ) : (
    <View style={styles.empty}>
      <Ionicons name="school-outline" size={56} color={colors.textTertiary} />
      <Text style={[styles.emptyTitle, { color: colors.textSecondary }]}>
        {tr("Aucune vidéo analysée", "No analysed video yet")}
      </Text>
      <Text style={[styles.emptyText, { color: colors.textTertiary }]}>
        {tr(
          "Analyse une vidéo pour commencer à réviser.",
          "Analyse a video to start revising.",
        )}
      </Text>
      <Pressable
        onPress={() => router.push("/(tabs)" as never)}
        style={[styles.emptyBtn, { backgroundColor: colors.accentPrimary }]}
        accessibilityRole="button"
      >
        <Text style={styles.emptyBtnText}>
          {tr("Analyser une vidéo", "Analyse a video")}
        </Text>
      </Pressable>
    </View>
  );

  return (
    <View style={[styles.container, { backgroundColor: colors.bgPrimary }]}>
      <FlashList
        data={summaries}
        renderItem={renderItem}
        keyExtractor={(item) => item.id}
        extraData={progress}
        ListHeaderComponent={header}
        ListEmptyComponent={empty}
        contentContainerStyle={{
          paddingTop: insets.top + sp.lg,
          paddingHorizontal: sp.lg,
          paddingBottom: tabBarFootprint + sp.lg,
        }}
        showsVerticalScrollIndicator={false}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
  },
  headerBlock: {
    gap: sp.md,
    marginBottom: sp.md,
  },
  title: {
    ...textStyles.displaySm,
  },
  subtitle: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.sm,
    marginTop: -sp.sm,
  },
  block: {
    gap: sp.sm,
  },
  sectionTitle: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.lg,
    marginTop: sp.sm,
  },
  voiceCard: {
    flexDirection: "row",
    alignItems: "center",
    gap: sp.md,
    padding: sp.lg,
    borderRadius: borderRadius.lg,
    borderWidth: 1,
  },
  voiceIcon: {
    width: 40,
    height: 40,
    borderRadius: 20,
    alignItems: "center",
    justifyContent: "center",
  },
  voiceText: {
    flex: 1,
    gap: 2,
  },
  voiceTitle: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.base,
  },
  voiceSubtitle: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.xs,
  },
  resumeCard: {
    flexDirection: "row",
    alignItems: "center",
    gap: sp.md,
    padding: sp.md,
    borderRadius: borderRadius.lg,
    borderWidth: 1,
  },
  resumeInfo: {
    flex: 1,
  },
  resumeTitle: {
    fontFamily: fontFamily.bodyMedium,
    fontSize: fontSize.sm,
  },
  resumeSubtitle: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.xs,
    marginTop: 2,
  },
  loading: {
    paddingVertical: sp["3xl"],
    alignItems: "center",
  },
  empty: {
    alignItems: "center",
    paddingVertical: sp["3xl"],
    gap: sp.md,
  },
  emptyTitle: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.lg,
  },
  emptyText: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.sm,
    textAlign: "center",
  },
  emptyBtn: {
    marginTop: sp.sm,
    paddingVertical: sp.md,
    paddingHorizontal: sp["2xl"],
    borderRadius: borderRadius.full,
  },
  emptyBtnText: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.base,
    color: "#ffffff",
  },
});
