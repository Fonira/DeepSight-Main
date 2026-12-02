/**
 * mobile/app/(tabs)/tutor.tsx — onglet Tuteur.
 *
 * Réunit les révisions (flashcards, quiz) et le Tuteur (dialogue écrit sur
 * une vidéo, appel vocal sur toutes les analyses). Remplace les onglets
 * Étude et Hub.
 */

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { View, Text, Pressable, StyleSheet } from "react-native";
import { FlashList } from "@shopify/flash-list";
import { Ionicons } from "@expo/vector-icons";
import { useRouter } from "expo-router";
import * as Haptics from "expo-haptics";

import { AppHeader } from "@/components/navigation/AppHeader";
import { useTheme } from "@/contexts/ThemeContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { useAuth } from "@/contexts/AuthContext";
import { useTabBarFootprint } from "@/hooks/useTabBarFootprint";
import { useIsOffline } from "@/hooks/useNetworkStatus";
import { useStudyStore } from "@/stores/studyStore";
import { historyApi } from "@/services/api";
import { OfflineCache, CachePriority } from "@/services/OfflineCache";
import { normalizePlanId } from "@/config/planPrivileges";
import { StatsCard } from "@/components/study/StatsCard";
import { TutorVideoRow } from "@/components/tutor/TutorVideoRow";
import { DeepSightSpinner } from "@/components/ui/DeepSightSpinner";
import { reviseRoute, type ReviseMode } from "@/utils/appRoutes";
import {
  averageQuizScore,
  hasIncompleteDeck,
  progressLabel,
} from "@/utils/studyProgress";
import type { AnalysisSummary } from "@/types";
import { sp, borderRadius } from "@/theme/spacing";
import { fontFamily, fontSize, textStyles } from "@/theme/typography";

const CACHE_KEY = "study_summaries";
const HISTORY_PAGE_SIZE = 50;

export default function TutorScreen() {
  const router = useRouter();
  const tabBarFootprint = useTabBarFootprint();
  const { colors } = useTheme();
  const { tr } = useLanguage();
  const { user } = useAuth();
  const isOffline = useIsOffline();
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

  const labels = useMemo(
    () => ({
      flashcards: tr("Flashcards", "Flashcards"),
      quiz: tr("Quiz", "Quiz"),
      dialogue: tr("Tuteur", "Tutor"),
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
      <Text style={[styles.subtitle, { color: colors.textTertiary }]}>
        {tr(
          "Choisis une vidéo : le Tuteur te fait réviser à partir de son analyse, par écrit ou à l'oral.",
          "Pick a video: the Tutor helps you revise from its analysis, in writing or out loud.",
        )}
      </Text>

      <View style={styles.block}>
        <StatsCard stats={stats} averageScore={averageScore} />
      </View>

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
      <AppHeader title={tr("Tuteur", "Tutor")} />
      <FlashList
        data={summaries}
        renderItem={renderItem}
        keyExtractor={(item) => item.id}
        extraData={progress}
        ListHeaderComponent={header}
        ListEmptyComponent={empty}
        contentContainerStyle={{
          paddingTop: sp.sm,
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
  subtitle: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.sm,
  },
  block: {
    gap: sp.sm,
  },
  sectionTitle: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.lg,
    marginTop: sp.sm,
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
