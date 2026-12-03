/**
 * ActiveAnalyses — section « En cours » de l'accueil.
 *
 * Affiche les analyses lancées depuis l'app et suivies en arrière-plan :
 *   - en cours : progression, toucher = écran de progression ;
 *   - prête (pas encore ouverte) : toucher = l'analyse ;
 *   - échouée : Réessayer / Retirer.
 */

import React, { useCallback, useMemo } from "react";
import { View, Text, Pressable, StyleSheet, Alert } from "react-native";
import { Image } from "expo-image";
import { Ionicons } from "@expo/vector-icons";
import { router } from "expo-router";
import { useTheme } from "@/contexts/ThemeContext";
import { useLanguage } from "@/contexts/LanguageContext";
import {
  useAnalysisTasksStore,
  type AnalysisTask,
} from "@/stores/analysisTasksStore";
import { useLaunchAnalysis } from "@/hooks/useLaunchAnalysis";
import { sp, borderRadius } from "@/theme/spacing";
import { fontFamily, fontSize } from "@/theme/typography";
import { palette } from "@/theme/colors";

/** Tâches à montrer sur l'accueil, plus récentes d'abord. */
export function visibleTasks(tasks: AnalysisTask[]): AnalysisTask[] {
  return tasks.filter(
    (t) => t.status === "running" || t.status === "failed" || !t.seen,
  );
}

export const ActiveAnalyses: React.FC = () => {
  const { colors } = useTheme();
  const { tr } = useLanguage();
  const tasks = useAnalysisTasksStore((s) => s.tasks);
  const markSeen = useAnalysisTasksStore((s) => s.markSeen);
  const removeTask = useAnalysisTasksStore((s) => s.removeTask);
  const launchAnalysis = useLaunchAnalysis();

  const items = useMemo(() => visibleTasks(tasks), [tasks]);

  const open = useCallback(
    (task: AnalysisTask) => {
      if (task.status === "completed" && task.summaryId) {
        markSeen(task.summaryId);
        router.push({
          pathname: "/(tabs)/analysis/[id]",
          params: { id: task.summaryId },
        });
        return;
      }
      router.push({
        pathname: "/(tabs)/analysis/[id]",
        params: { id: task.taskId },
      });
    },
    [markSeen],
  );

  const retry = useCallback(
    async (task: AnalysisTask) => {
      try {
        const taskId = await launchAnalysis({
          url: task.url,
          platform: task.platform,
          thumbnail: task.thumbnail,
        });
        removeTask(task.taskId);
        router.push({
          pathname: "/(tabs)/analysis/[id]",
          params: { id: taskId },
        });
      } catch (err) {
        Alert.alert(
          tr("L'analyse n'a pas démarré", "The analysis did not start"),
          err instanceof Error
            ? err.message
            : tr("Réessaie dans un instant.", "Try again in a moment."),
        );
      }
    },
    [launchAnalysis, removeTask, tr],
  );

  if (items.length === 0) return null;

  return (
    <View style={styles.section} testID="active-analyses">
      <Text style={[styles.sectionTitle, { color: colors.textPrimary }]}>
        {tr("En cours", "In progress")}
      </Text>
      {items.map((task) => {
        const running = task.status === "running";
        const failed = task.status === "failed";
        const title =
          task.title ||
          (running
            ? tr("Analyse en cours…", "Analysing…")
            : tr("Ta vidéo", "Your video"));
        const subtitle = running
          ? tr(
              "Continue sans toi — on te prévient à la fin.",
              "Runs without you — we'll let you know when it's done.",
            )
          : failed
            ? task.error || tr("L'analyse a échoué.", "The analysis failed.")
            : tr("Prête — touche pour la lire", "Ready — tap to read it");

        return (
          <Pressable
            key={task.taskId}
            onPress={() => open(task)}
            style={({ pressed }) => [
              styles.card,
              {
                backgroundColor: colors.bgElevated,
                borderColor: failed
                  ? colors.accentError + "55"
                  : running
                    ? colors.border
                    : palette.green + "55",
                opacity: pressed ? 0.85 : 1,
              },
            ]}
            accessibilityRole="button"
            accessibilityLabel={`${title}. ${subtitle}`}
            testID={`active-analysis-${task.taskId}`}
          >
            {task.thumbnail ? (
              <Image
                source={{ uri: task.thumbnail }}
                style={styles.thumb}
                contentFit="cover"
              />
            ) : (
              <View
                style={[
                  styles.thumb,
                  styles.thumbFallback,
                  { backgroundColor: colors.bgCard },
                ]}
              >
                <Ionicons
                  name="videocam-outline"
                  size={18}
                  color={colors.textTertiary}
                />
              </View>
            )}
            <View style={styles.body}>
              <View style={styles.titleRow}>
                <Text
                  style={[styles.title, { color: colors.textPrimary }]}
                  numberOfLines={1}
                >
                  {title}
                </Text>
                <Ionicons
                  name={
                    running
                      ? "hourglass-outline"
                      : failed
                        ? "alert-circle"
                        : "checkmark-circle"
                  }
                  size={16}
                  color={
                    running
                      ? palette.gold
                      : failed
                        ? colors.accentError
                        : palette.green
                  }
                />
              </View>
              <Text
                style={[styles.subtitle, { color: colors.textTertiary }]}
                numberOfLines={2}
              >
                {subtitle}
              </Text>
              {running ? (
                <View
                  style={[styles.track, { backgroundColor: colors.border }]}
                >
                  <View
                    style={[
                      styles.fill,
                      {
                        backgroundColor: palette.gold,
                        width: `${Math.max(task.progress, 5)}%`,
                      },
                    ]}
                  />
                </View>
              ) : null}
              {failed ? (
                <View style={styles.actions}>
                  <Pressable
                    onPress={() => retry(task)}
                    hitSlop={6}
                    accessibilityRole="button"
                    testID={`active-analysis-retry-${task.taskId}`}
                  >
                    <Text style={[styles.action, { color: palette.gold }]}>
                      {tr("Réessayer", "Retry")}
                    </Text>
                  </Pressable>
                  <Pressable
                    onPress={() => removeTask(task.taskId)}
                    hitSlop={6}
                    accessibilityRole="button"
                    testID={`active-analysis-remove-${task.taskId}`}
                  >
                    <Text
                      style={[styles.action, { color: colors.textTertiary }]}
                    >
                      {tr("Retirer", "Remove")}
                    </Text>
                  </Pressable>
                </View>
              ) : null}
            </View>
          </Pressable>
        );
      })}
    </View>
  );
};

const styles = StyleSheet.create({
  section: {
    gap: sp.sm,
  },
  sectionTitle: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.lg,
    marginBottom: sp.xs,
  },
  card: {
    flexDirection: "row",
    gap: sp.md,
    padding: sp.md,
    borderRadius: borderRadius.lg,
    borderWidth: 1,
  },
  thumb: {
    width: 64,
    height: 44,
    borderRadius: borderRadius.sm,
  },
  thumbFallback: {
    alignItems: "center",
    justifyContent: "center",
  },
  body: {
    flex: 1,
    gap: 4,
  },
  titleRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: sp.sm,
  },
  title: {
    flex: 1,
    fontFamily: fontFamily.bodyMedium,
    fontSize: fontSize.sm,
  },
  subtitle: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.xs,
  },
  track: {
    height: 4,
    borderRadius: 2,
    overflow: "hidden",
    marginTop: 2,
  },
  fill: {
    height: 4,
    borderRadius: 2,
  },
  actions: {
    flexDirection: "row",
    gap: sp.lg,
    marginTop: 2,
  },
  action: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.xs,
  },
});

export default ActiveAnalyses;
