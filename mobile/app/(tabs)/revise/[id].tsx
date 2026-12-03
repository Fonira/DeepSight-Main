/**
 * mobile/app/(tabs)/revise/[id].tsx — réviser une vidéo.
 *
 * Réviser une vidéo : flashcards, quiz, et le Tuteur de cette vidéo — par
 * écrit (dialogue) ou à l'oral (VoiceTutorSession : tour par tour, voix du
 * Tuteur accélérable ×2 en maintenant un bouton). Le Tuteur part de
 * l'analyse de la vidéo, pas de toute la bibliothèque.
 * Ouvert depuis l'onglet Tuteur, l'écran d'analyse (« Réviser ») ou un
 * passage surligné. Le paramètre `mode` ouvre directement un exercice ;
 * le fermer revient alors à l'écran précédent.
 *
 * Flashcards et quiz : tous les plans (comme le backend sur mobile).
 * Dialogue : Pro et Expert (fonction `companion_dialogue` côté serveur).
 * Oral : offres avec appels vocaux (useVoiceChatGate) ; minutes vocales décomptées.
 */

import React, { useCallback, useRef, useState } from "react";
import {
  View,
  Text,
  Pressable,
  ScrollView,
  StyleSheet,
  Alert,
  BackHandler,
  Platform,
} from "react-native";
import { Image } from "expo-image";
import { Ionicons } from "@expo/vector-icons";
import { useLocalSearchParams, useRouter, useFocusEffect } from "expo-router";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { useQuery } from "@tanstack/react-query";
import * as Haptics from "expo-haptics";

import { useTheme } from "@/contexts/ThemeContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { useAuth } from "@/contexts/AuthContext";
import { useVoiceChatGate } from "@/contexts/PlanContext";
import { AppHeader } from "@/components/navigation/AppHeader";
import { useTabBarFootprint } from "@/hooks/useTabBarFootprint";
import { useTabBarStore } from "@/stores/tabBarStore";
import { useStudyStore } from "@/stores/studyStore";
import { videoApi } from "@/services/api";
import { normalizePlanId } from "@/config/planPrivileges";
import { FlashcardDeck } from "@/components/study/FlashcardDeck";
import { MultiAnswerQuiz } from "@/components/study/MultiAnswerQuiz";
import { TutorDialogue } from "@/components/tutor/TutorDialogue";
import { VoiceTutorSession } from "@/components/tutor/VoiceTutorSession";
import type { ReviseMode } from "@/utils/appRoutes";
import { sp, borderRadius } from "@/theme/spacing";
import { fontFamily, fontSize } from "@/theme/typography";
import { palette } from "@/theme/colors";

function parseMode(value: unknown): ReviseMode | null {
  return value === "flashcards" ||
    value === "quiz" ||
    value === "dialogue" ||
    value === "voice"
    ? value
    : null;
}

export default function ReviseScreen() {
  const params = useLocalSearchParams<{ id: string; mode?: string }>();
  const id = String(params.id ?? "");
  const paramMode = parseMode(params.mode);
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const tabBarFootprint = useTabBarFootprint();
  const { colors } = useTheme();
  const { tr } = useLanguage();
  const { user } = useAuth();
  const voiceGate = useVoiceChatGate();
  const progress = useStudyStore((s) => s.progress[id]);
  const setTabBarHidden = useTabBarStore((s) => s.setTabBarHidden);

  const isFree =
    normalizePlanId(user?.plan) === "free" && !Boolean(user?.is_admin);

  const [active, setActive] = useState<ReviseMode | null>(paramMode);
  // Exercice ouvert par le paramètre `mode` : le fermer revient en arrière.
  const openedFromParam = useRef(Boolean(paramMode));

  // L'écran reste monté entre deux visites (onglet caché) : on resynchronise
  // l'exercice actif à chaque arrivée.
  useFocusEffect(
    useCallback(() => {
      setActive(paramMode);
      openedFromParam.current = Boolean(paramMode);
    }, [paramMode, id]),
  );

  // Plein écran pendant un exercice.
  useFocusEffect(
    useCallback(() => {
      setTabBarHidden(active !== null);
      return () => setTabBarHidden(false);
    }, [active, setTabBarHidden]),
  );

  const { data: summary } = useQuery({
    queryKey: ["summary", id],
    queryFn: () => videoApi.getSummary(id),
    enabled: Boolean(id),
    staleTime: 60_000,
  });

  const goBack = useCallback(() => {
    if (router.canGoBack()) router.back();
    else router.replace("/(tabs)/tutor" as never);
  }, [router]);

  const closeExercise = useCallback(() => {
    if (openedFromParam.current) {
      openedFromParam.current = false;
      // Le paramètre est vidé pour qu'une prochaine visite identique rouvre
      // bien l'exercice.
      router.setParams({ mode: undefined } as never);
      goBack();
      return;
    }
    setActive(null);
  }, [goBack, router]);

  const openSubscription = useCallback(() => {
    router.push("/(tabs)/subscription" as never);
  }, [router]);

  // Android : le bouton retour ferme d'abord l'exercice en cours (comme la
  // croix), au lieu de quitter l'écran en perdant la progression affichée.
  useFocusEffect(
    useCallback(() => {
      if (Platform.OS !== "android" || active === null) return undefined;
      const subscription = BackHandler.addEventListener(
        "hardwareBackPress",
        () => {
          closeExercise();
          return true;
        },
      );
      return () => subscription.remove();
    }, [active, closeExercise]),
  );

  const openExercise = useCallback(
    (mode: ReviseMode) => {
      Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light).catch(() => {});
      if (mode === "dialogue" && isFree) {
        Alert.alert(
          tr("Discuter avec le Tuteur", "Chat with the Tutor"),
          tr(
            "Le dialogue avec le Tuteur est inclus dans les offres Pro et Expert.",
            "The Tutor dialogue is included in the Pro and Expert plans.",
          ),
          [
            { text: tr("Plus tard", "Later"), style: "cancel" },
            {
              text: tr("Voir les offres", "See plans"),
              onPress: openSubscription,
            },
          ],
        );
        return;
      }
      openedFromParam.current = false;
      setActive(mode);
    },
    [isFree, openSubscription, tr],
  );

  // Réviser à l'oral : le Tuteur de cette vidéo, tour par tour.
  const openVoiceTutor = useCallback(() => {
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light).catch(() => {});
    if (voiceGate.requiresUpgrade) {
      Alert.alert(
        tr("Réviser à l'oral", "Revise out loud"),
        tr(
          "Le Tuteur oral est inclus dans les offres Pro et Expert.",
          "The spoken Tutor is included in the Pro and Expert plans.",
        ),
        [
          { text: tr("Plus tard", "Later"), style: "cancel" },
          {
            text: tr("Voir les offres", "See plans"),
            onPress: openSubscription,
          },
        ],
      );
      return;
    }
    openedFromParam.current = false;
    setActive("voice");
  }, [voiceGate.requiresUpgrade, tr, openSubscription]);

  // ── Exercices en plein écran ────────────────────────────────────────────
  if (active === "flashcards" && id) {
    return <FlashcardDeck summaryId={id} onClose={closeExercise} />;
  }
  if (active === "quiz" && id) {
    return <MultiAnswerQuiz summaryId={id} onClose={closeExercise} />;
  }
  if (active === "voice" && id) {
    if (voiceGate.requiresUpgrade) {
      return (
        <View
          style={[
            styles.locked,
            { backgroundColor: colors.bgPrimary, paddingTop: insets.top },
          ]}
          testID="revise-voice-locked"
        >
          <Ionicons name="lock-closed" size={40} color={palette.gold} />
          <Text style={[styles.lockedTitle, { color: colors.textPrimary }]}>
            {tr("Réviser à l'oral", "Revise out loud")}
          </Text>
          <Text style={[styles.lockedText, { color: colors.textSecondary }]}>
            {tr(
              "Inclus dans les offres Pro et Expert.",
              "Included in the Pro and Expert plans.",
            )}
          </Text>
          <Pressable
            onPress={openSubscription}
            style={[styles.primaryBtn, { backgroundColor: palette.gold }]}
            accessibilityRole="button"
          >
            <Text style={styles.primaryBtnText}>
              {tr("Voir les offres", "See plans")}
            </Text>
          </Pressable>
          <Pressable
            onPress={closeExercise}
            style={styles.secondaryBtn}
            accessibilityRole="button"
          >
            <Text
              style={[styles.secondaryBtnText, { color: colors.textTertiary }]}
            >
              {tr("Retour", "Back")}
            </Text>
          </Pressable>
        </View>
      );
    }
    if (!summary) {
      return (
        <View
          style={[styles.locked, { backgroundColor: colors.bgPrimary }]}
          testID="revise-voice-loading"
        >
          <Text style={[styles.lockedText, { color: colors.textTertiary }]}>
            {tr("Chargement…", "Loading…")}
          </Text>
        </View>
      );
    }
    return (
      <VoiceTutorSession
        summaryId={Number(id)}
        videoTitle={summary.title || tr("Cette vidéo", "This video")}
        onClose={closeExercise}
        onUpgrade={openSubscription}
      />
    );
  }
  if (active === "dialogue" && id) {
    if (isFree) {
      return (
        <View
          style={[
            styles.locked,
            { backgroundColor: colors.bgPrimary, paddingTop: insets.top },
          ]}
        >
          <Ionicons name="lock-closed" size={40} color={palette.gold} />
          <Text style={[styles.lockedTitle, { color: colors.textPrimary }]}>
            {tr("Discuter avec le Tuteur", "Chat with the Tutor")}
          </Text>
          <Text style={[styles.lockedText, { color: colors.textSecondary }]}>
            {tr(
              "Inclus dans les offres Pro et Expert.",
              "Included in the Pro and Expert plans.",
            )}
          </Text>
          <Pressable
            onPress={openSubscription}
            style={[styles.primaryBtn, { backgroundColor: palette.gold }]}
            accessibilityRole="button"
          >
            <Text style={styles.primaryBtnText}>
              {tr("Voir les offres", "See plans")}
            </Text>
          </Pressable>
          <Pressable
            onPress={closeExercise}
            style={styles.secondaryBtn}
            accessibilityRole="button"
          >
            <Text
              style={[styles.secondaryBtnText, { color: colors.textTertiary }]}
            >
              {tr("Retour", "Back")}
            </Text>
          </Pressable>
        </View>
      );
    }
    if (!summary) {
      return (
        <View
          style={[styles.locked, { backgroundColor: colors.bgPrimary }]}
          testID="revise-dialogue-loading"
        >
          <Text style={[styles.lockedText, { color: colors.textTertiary }]}>
            {tr("Chargement…", "Loading…")}
          </Text>
        </View>
      );
    }
    return (
      <TutorDialogue
        summaryId={Number(id)}
        videoTitle={summary.title || tr("Cette vidéo", "This video")}
        onClose={closeExercise}
      />
    );
  }

  // ── Menu ────────────────────────────────────────────────────────────────
  const flashcardsSubtitle =
    progress && progress.flashcardsTotal > 0
      ? tr(
          `${progress.flashcardsCompleted}/${progress.flashcardsTotal} cartes sues`,
          `${progress.flashcardsCompleted}/${progress.flashcardsTotal} cards known`,
        )
      : tr(
          "Mémorise l'essentiel, carte par carte",
          "Memorise the key points, card by card",
        );
  const quizSubtitle =
    progress && progress.quizTotal > 0
      ? tr(
          `Dernier score : ${progress.quizScore}/${progress.quizTotal}`,
          `Last score: ${progress.quizScore}/${progress.quizTotal}`,
        )
      : tr("Teste ta compréhension", "Test your understanding");

  return (
    <View style={[styles.container, { backgroundColor: colors.bgPrimary }]}>
      <AppHeader showBack onBack={goBack} title={tr("Réviser", "Revise")} />
      <ScrollView
        contentContainerStyle={[
          styles.content,
          {
            paddingTop: sp.sm,
            paddingBottom: tabBarFootprint + sp.lg,
          },
        ]}
        showsVerticalScrollIndicator={false}
      >
        <View
          style={[
            styles.videoCard,
            { backgroundColor: colors.bgElevated, borderColor: colors.border },
          ]}
        >
          {summary?.thumbnail ? (
            <Image
              source={{ uri: summary.thumbnail }}
              style={styles.thumb}
              contentFit="cover"
              transition={150}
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
                size={22}
                color={colors.textTertiary}
              />
            </View>
          )}
          <View style={styles.videoInfo}>
            <Text
              style={[styles.videoTitle, { color: colors.textPrimary }]}
              numberOfLines={2}
            >
              {summary?.title || tr("Chargement…", "Loading…")}
            </Text>
            {summary?.channel ? (
              <Text
                style={[styles.videoChannel, { color: colors.textTertiary }]}
                numberOfLines={1}
              >
                {summary.channel}
              </Text>
            ) : null}
          </View>
        </View>

        <ExerciseCard
          icon="albums-outline"
          title={tr("Flashcards", "Flashcards")}
          subtitle={flashcardsSubtitle}
          onPress={() => openExercise("flashcards")}
          testID="revise-open-flashcards"
        />
        <ExerciseCard
          icon="help-circle-outline"
          title={tr("Quiz", "Quiz")}
          subtitle={quizSubtitle}
          onPress={() => openExercise("quiz")}
          testID="revise-open-quiz"
        />
        <Text style={[styles.sectionLabel, { color: colors.textSecondary }]}>
          {tr("Le Tuteur de cette vidéo", "This video's Tutor")}
        </Text>
        <ExerciseCard
          icon="school-outline"
          title={tr("Discuter avec le Tuteur", "Chat with the Tutor")}
          subtitle={tr(
            "Il te questionne par écrit à partir de l'analyse de cette vidéo",
            "It asks you questions in writing, from this video's analysis",
          )}
          locked={isFree}
          onPress={() => openExercise("dialogue")}
          testID="revise-open-dialogue"
        />
        {voiceGate.available ? (
          <ExerciseCard
            icon="mic-outline"
            title={tr(
              "Réviser à l'oral avec le Tuteur",
              "Revise out loud with the Tutor",
            )}
            subtitle={tr(
              "Il t'interroge à voix haute et corrige tes réponses — maintiens ×2 pour accélérer sa voix",
              "It quizzes you out loud and corrects your answers — hold ×2 to speed up its voice",
            )}
            locked={voiceGate.requiresUpgrade}
            onPress={openVoiceTutor}
            testID="revise-open-voice-tutor"
          />
        ) : null}

        <Pressable
          onPress={() =>
            router.push({
              pathname: "/(tabs)/analysis/[id]",
              params: { id },
            } as never)
          }
          style={styles.analysisLink}
          accessibilityRole="link"
        >
          <Ionicons
            name="document-text-outline"
            size={18}
            color={colors.textTertiary}
          />
          <Text
            style={[styles.analysisLinkText, { color: colors.textTertiary }]}
          >
            {tr("Revoir l'analyse", "Open the analysis")}
          </Text>
        </Pressable>
      </ScrollView>
    </View>
  );
}

interface ExerciseCardProps {
  icon: keyof typeof Ionicons.glyphMap;
  title: string;
  subtitle: string;
  locked?: boolean;
  onPress: () => void;
  testID?: string;
}

const ExerciseCard: React.FC<ExerciseCardProps> = ({
  icon,
  title,
  subtitle,
  locked = false,
  onPress,
  testID,
}) => {
  const { colors } = useTheme();
  return (
    <Pressable
      onPress={onPress}
      style={({ pressed }) => [
        styles.exerciseCard,
        {
          backgroundColor: colors.bgElevated,
          borderColor: colors.border,
          opacity: pressed ? 0.85 : 1,
        },
      ]}
      accessibilityRole="button"
      accessibilityLabel={title}
      testID={testID}
    >
      <View
        style={[styles.exerciseIcon, { backgroundColor: palette.gold + "1A" }]}
      >
        <Ionicons name={icon} size={22} color={palette.gold} />
      </View>
      <View style={styles.exerciseText}>
        <Text style={[styles.exerciseTitle, { color: colors.textPrimary }]}>
          {title}
        </Text>
        <Text
          style={[styles.exerciseSubtitle, { color: colors.textTertiary }]}
          numberOfLines={2}
        >
          {subtitle}
        </Text>
      </View>
      <Ionicons
        name={locked ? "lock-closed" : "chevron-forward"}
        size={18}
        color={locked ? palette.gold : colors.textTertiary}
      />
    </Pressable>
  );
};

const styles = StyleSheet.create({
  container: {
    flex: 1,
  },
  content: {
    paddingHorizontal: sp.lg,
    gap: sp.md,
  },
  header: {
    flexDirection: "row",
    alignItems: "center",
    gap: sp.sm,
    marginBottom: sp.sm,
  },
  backBtn: {
    width: 40,
    height: 40,
    alignItems: "center",
    justifyContent: "center",
  },
  headerTitle: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.xl,
  },
  videoCard: {
    flexDirection: "row",
    alignItems: "center",
    gap: sp.md,
    padding: sp.md,
    borderRadius: borderRadius.lg,
    borderWidth: 1,
    marginBottom: sp.sm,
  },
  thumb: {
    width: 88,
    height: 50,
    borderRadius: borderRadius.sm,
  },
  thumbFallback: {
    alignItems: "center",
    justifyContent: "center",
  },
  videoInfo: {
    flex: 1,
    gap: 2,
  },
  videoTitle: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.sm,
  },
  videoChannel: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.xs,
  },
  sectionLabel: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.sm,
    marginTop: sp.sm,
  },
  exerciseCard: {
    flexDirection: "row",
    alignItems: "center",
    gap: sp.md,
    padding: sp.lg,
    borderRadius: borderRadius.lg,
    borderWidth: 1,
  },
  exerciseIcon: {
    width: 44,
    height: 44,
    borderRadius: 22,
    alignItems: "center",
    justifyContent: "center",
  },
  exerciseText: {
    flex: 1,
    gap: 2,
  },
  exerciseTitle: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.base,
  },
  exerciseSubtitle: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.xs,
  },
  analysisLink: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    gap: sp.xs,
    paddingVertical: sp.lg,
  },
  analysisLinkText: {
    fontFamily: fontFamily.bodyMedium,
    fontSize: fontSize.sm,
  },
  locked: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
    paddingHorizontal: sp["2xl"],
    gap: sp.md,
  },
  lockedTitle: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.lg,
    textAlign: "center",
  },
  lockedText: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.sm,
    textAlign: "center",
  },
  primaryBtn: {
    marginTop: sp.md,
    paddingVertical: sp.md,
    paddingHorizontal: sp["2xl"],
    borderRadius: borderRadius.full,
  },
  primaryBtnText: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.base,
    color: "#ffffff",
  },
  secondaryBtn: {
    paddingVertical: sp.md,
  },
  secondaryBtnText: {
    fontFamily: fontFamily.bodyMedium,
    fontSize: fontSize.sm,
  },
});
