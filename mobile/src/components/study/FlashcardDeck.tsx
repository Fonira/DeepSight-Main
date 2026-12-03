/**
 * FlashcardDeck - Mode Flashcards plein écran
 * Flip 3D Reanimated + Swipe GestureHandler + Haptics
 *
 * Gestes : toucher la carte la retourne ; glisser de gauche à droite passe à
 * la suivante (« je savais ») ; glisser vers la gauche la garde à revoir.
 * Mode d'emploi à la première utilisation (StudyCoachMarks), rouvrable « ? ».
 */

import React, { useState, useCallback, useEffect } from "react";
import { View, Text, StyleSheet, Pressable, Dimensions } from "react-native";
import Animated, {
  useSharedValue,
  useAnimatedStyle,
  withSpring,
  withTiming,
  interpolate,
  runOnJS,
  Extrapolation,
} from "react-native-reanimated";
import {
  Gesture,
  GestureDetector,
  GestureHandlerRootView,
} from "react-native-gesture-handler";
import * as Haptics from "expo-haptics";
import { Ionicons } from "@expo/vector-icons";
import { useTheme } from "../../contexts/ThemeContext";
import { useLanguage } from "../../contexts/LanguageContext";
import { useStudy } from "../../hooks/useStudy";
import { studyErrorMessage } from "../../utils/studyErrors";
import { StudyLoadError } from "./StudyLoadError";
import { sp, borderRadius } from "../../theme/spacing";
import { fontFamily, fontSize } from "../../theme/typography";
import { springs, duration } from "../../theme/animations";
import { MicroConfetti } from "./MicroConfetti";
import { FlashcardProgress } from "./FlashcardProgress";
import {
  StudyCoachMarks,
  StudyHelpButton,
  useStudyHelp,
  FLASHCARDS_HELP_KEY,
} from "./StudyCoachMarks";
import type { Flashcard } from "../../types/v2";

const { width: SCREEN_WIDTH } = Dimensions.get("window");
const SWIPE_THRESHOLD = 100;

interface FlashcardDeckProps {
  summaryId: string;
  onClose: () => void;
}

export const FlashcardDeck: React.FC<FlashcardDeckProps> = ({
  summaryId,
  onClose,
}) => {
  const { colors } = useTheme();
  const { t, tr } = useLanguage();
  const { generateFlashcards, saveProgress } = useStudy(summaryId);

  const [cards, setCards] = useState<Flashcard[]>([]);
  const [index, setIndex] = useState(0);
  const [known, setKnown] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [finished, setFinished] = useState(false);
  const [isFlipped, setIsFlipped] = useState(false);
  const [showConfetti, setShowConfetti] = useState(false);

  // Mode d'emploi : à la première utilisation, une fois les cartes prêtes.
  const help = useStudyHelp(
    FLASHCARDS_HELP_KEY,
    !loading && !loadError && cards.length > 0,
  );

  // Animation values
  const flipY = useSharedValue(0);
  const translateX = useSharedValue(0);
  const cardOpacity = useSharedValue(1);
  const entryY = useSharedValue(30);

  useEffect(() => {
    let mounted = true;
    setLoading(true);
    setLoadError(null);
    (async () => {
      try {
        const result = await generateFlashcards();
        if (mounted) {
          setCards(result);
          entryY.value = withSpring(0, springs.bouncy);
        }
      } catch (error: unknown) {
        if (mounted) setLoadError(studyErrorMessage(error, tr));
      } finally {
        if (mounted) setLoading(false);
      }
    })();
    return () => {
      mounted = false;
    };
    // tr volontairement hors dépendances : changer de langue ne relance pas la génération
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [generateFlashcards, entryY, loadAttempt]);

  const advanceCard = useCallback(
    (isKnown: boolean) => {
      if (isKnown) {
        setKnown((prev) => prev + 1);
        setShowConfetti(true);
      }
      setIsFlipped(false);
      flipY.value = 0;

      if (index + 1 >= cards.length) {
        const finalKnown = isKnown ? known + 1 : known;
        saveProgress({
          flashcardsCompleted: finalKnown,
          flashcardsTotal: cards.length,
        });
        setFinished(true);
      } else {
        setIndex((prev) => prev + 1);
        setShowConfetti(false);
        entryY.value = 30;
        entryY.value = withSpring(0, springs.bouncy);
      }
    },
    [index, cards.length, known, saveProgress, flipY, entryY],
  );

  const handleFlip = useCallback(() => {
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium);
    const target = isFlipped ? 0 : 180;
    flipY.value = withSpring(target, springs.gentle);
    setIsFlipped(!isFlipped);
  }, [isFlipped, flipY]);

  // Swipe gesture
  const panGesture = Gesture.Pan()
    .onUpdate((e) => {
      translateX.value = e.translationX;
    })
    .onEnd((e) => {
      if (e.translationX > SWIPE_THRESHOLD) {
        translateX.value = withTiming(
          SCREEN_WIDTH,
          { duration: duration.base },
          () => {
            runOnJS(Haptics.notificationAsync)(
              Haptics.NotificationFeedbackType.Success,
            );
            translateX.value = 0;
            cardOpacity.value = 1;
            runOnJS(advanceCard)(true);
          },
        );
      } else if (e.translationX < -SWIPE_THRESHOLD) {
        translateX.value = withTiming(
          -SCREEN_WIDTH,
          { duration: duration.base },
          () => {
            runOnJS(Haptics.notificationAsync)(
              Haptics.NotificationFeedbackType.Error,
            );
            translateX.value = 0;
            cardOpacity.value = 1;
            runOnJS(advanceCard)(false);
          },
        );
      } else {
        translateX.value = withSpring(0, springs.gentle);
      }
    });

  const tapGesture = Gesture.Tap().onEnd(() => {
    runOnJS(handleFlip)();
  });

  const composed = Gesture.Race(panGesture, tapGesture);

  // Animated styles
  const cardStyle = useAnimatedStyle(() => {
    const rotate = interpolate(
      translateX.value,
      [-SCREEN_WIDTH, 0, SCREEN_WIDTH],
      [-15, 0, 15],
      Extrapolation.CLAMP,
    );
    // Scale down slightly at midpoint of flip for depth illusion
    const flipScale = interpolate(
      flipY.value,
      [0, 90, 180],
      [1, 0.92, 1],
      Extrapolation.CLAMP,
    );
    return {
      transform: [
        { translateX: translateX.value },
        { translateY: entryY.value },
        { rotateZ: `${rotate}deg` },
        { scale: flipScale },
      ],
    };
  });

  const frontStyle = useAnimatedStyle(() => {
    const shadowDepth = interpolate(
      flipY.value,
      [0, 90],
      [8, 24],
      Extrapolation.CLAMP,
    );
    const shadowX = interpolate(
      flipY.value,
      [0, 90],
      [0, 8],
      Extrapolation.CLAMP,
    );
    return {
      transform: [{ perspective: 1200 }, { rotateY: `${flipY.value}deg` }],
      opacity: interpolate(flipY.value, [0, 89, 90, 180], [1, 1, 0, 0]),
      backfaceVisibility: "hidden" as const,
      shadowOffset: { width: shadowX, height: shadowDepth },
      shadowOpacity: interpolate(
        flipY.value,
        [0, 45, 90],
        [0.15, 0.25, 0.35],
        Extrapolation.CLAMP,
      ),
      shadowRadius: shadowDepth * 1.2,
      elevation: shadowDepth,
    };
  });

  const backStyle = useAnimatedStyle(() => {
    const shadowDepth = interpolate(
      flipY.value,
      [90, 180],
      [24, 8],
      Extrapolation.CLAMP,
    );
    const shadowX = interpolate(
      flipY.value,
      [90, 180],
      [-8, 0],
      Extrapolation.CLAMP,
    );
    return {
      transform: [
        { perspective: 1200 },
        { rotateY: `${flipY.value - 180}deg` },
      ],
      opacity: interpolate(flipY.value, [0, 89, 90, 180], [0, 0, 1, 1]),
      backfaceVisibility: "hidden" as const,
      shadowOffset: { width: shadowX, height: shadowDepth },
      shadowOpacity: interpolate(
        flipY.value,
        [90, 135, 180],
        [0.35, 0.25, 0.15],
        Extrapolation.CLAMP,
      ),
      shadowRadius: shadowDepth * 1.2,
      elevation: shadowDepth,
    };
  });

  // Restart
  const handleRestart = useCallback(() => {
    setIndex(0);
    setKnown(0);
    setFinished(false);
    setIsFlipped(false);
    flipY.value = 0;
    entryY.value = 30;
    entryY.value = withSpring(0, springs.bouncy);
  }, [flipY, entryY]);

  if (loading) {
    return (
      <View style={[styles.container, { backgroundColor: colors.bgPrimary }]}>
        <CloseButton onClose={onClose} />
        <View style={styles.center}>
          <Ionicons name="albums-outline" size={48} color={colors.textMuted} />
          <Text style={[styles.loadingText, { color: colors.textSecondary }]}>
            Génération des flashcards...
          </Text>
        </View>
      </View>
    );
  }

  if (loadError) {
    return (
      <View style={[styles.container, { backgroundColor: colors.bgPrimary }]}>
        <CloseButton onClose={onClose} />
        <StudyLoadError
          message={loadError}
          retryLabel={t.errors.tryAgain}
          onRetry={() => setLoadAttempt((n) => n + 1)}
        />
      </View>
    );
  }

  if (cards.length === 0) {
    return (
      <View style={[styles.container, { backgroundColor: colors.bgPrimary }]}>
        <CloseButton onClose={onClose} />
        <View style={styles.center}>
          <Ionicons
            name="alert-circle-outline"
            size={48}
            color={colors.textMuted}
          />
          <Text style={[styles.loadingText, { color: colors.textSecondary }]}>
            Aucune flashcard disponible
          </Text>
        </View>
      </View>
    );
  }

  if (finished) {
    const pct = cards.length > 0 ? Math.round((known / cards.length) * 100) : 0;
    return (
      <View style={[styles.container, { backgroundColor: colors.bgPrimary }]}>
        <CloseButton onClose={onClose} />
        <View style={styles.center}>
          <Ionicons
            name={pct >= 60 ? "trophy" : "school"}
            size={64}
            color={pct >= 60 ? colors.accentWarning : colors.accentPrimary}
          />
          <Text style={[styles.finishTitle, { color: colors.textPrimary }]}>
            Terminé !
          </Text>
          <Text style={[styles.finishScore, { color: colors.accentPrimary }]}>
            {known}/{cards.length}
          </Text>
          <Text style={[styles.finishPct, { color: colors.textSecondary }]}>
            {pct}% maîtrisé
          </Text>
          <View style={styles.finishActions}>
            <Pressable
              style={[
                styles.finishBtn,
                { backgroundColor: colors.accentPrimary },
              ]}
              onPress={handleRestart}
            >
              <Text style={styles.finishBtnText}>Recommencer</Text>
            </Pressable>
            <Pressable
              style={[styles.finishBtn, { backgroundColor: colors.bgElevated }]}
              onPress={onClose}
            >
              <Text
                style={[styles.finishBtnText, { color: colors.textPrimary }]}
              >
                Fermer
              </Text>
            </Pressable>
          </View>
        </View>
      </View>
    );
  }

  const currentCard = cards[index];

  return (
    <GestureHandlerRootView
      style={[styles.container, { backgroundColor: colors.bgPrimary }]}
    >
      {/* Header */}
      <View style={styles.header}>
        <Pressable
          onPress={onClose}
          style={styles.closeBtn}
          accessibilityLabel="Fermer"
        >
          <Ionicons name="close" size={28} color={colors.textPrimary} />
        </Pressable>
        <FlashcardProgress
          progress={(index + 1) / cards.length}
          size={52}
          strokeWidth={4}
          label={`${index + 1}/${cards.length}`}
        />
        <StudyHelpButton onPress={help.open} testID="flashcards-help" />
      </View>

      {/* Swipe hints */}
      <View style={styles.hints}>
        <View style={styles.hint}>
          <Ionicons name="arrow-back" size={18} color={colors.accentError} />
          <Text style={[styles.hintText, { color: colors.accentError }]}>
            {tr("À revoir", "Review later")}
          </Text>
        </View>
        <View style={styles.hint}>
          <Text style={[styles.hintText, { color: colors.accentSuccess }]}>
            {tr("Je savais", "I knew it")}
          </Text>
          <Ionicons
            name="arrow-forward"
            size={18}
            color={colors.accentSuccess}
          />
        </View>
      </View>

      {/* Confetti burst on correct answer */}
      <MicroConfetti
        trigger={showConfetti}
        onComplete={() => setShowConfetti(false)}
      />

      {/* Card */}
      <View style={styles.cardArea}>
        <GestureDetector gesture={composed}>
          <Animated.View style={[styles.cardWrapper, cardStyle]}>
            {/* Front */}
            <Animated.View
              style={[
                styles.card,
                {
                  backgroundColor: colors.bgElevated,
                  borderColor: colors.border,
                },
                frontStyle,
              ]}
            >
              <Text style={[styles.cardLabel, { color: colors.accentPrimary }]}>
                QUESTION
              </Text>
              <Text style={[styles.cardText, { color: colors.textPrimary }]}>
                {currentCard.front}
              </Text>
              <Text style={[styles.tapHint, { color: colors.textMuted }]}>
                {tr(
                  "Touche la carte pour la retourner",
                  "Tap the card to flip it",
                )}
              </Text>
            </Animated.View>

            {/* Back */}
            <Animated.View
              style={[
                styles.card,
                styles.cardBack,
                {
                  backgroundColor: colors.bgElevated,
                  borderColor: colors.accentSecondary,
                },
                backStyle,
              ]}
            >
              <Text style={[styles.cardLabel, { color: colors.accentSuccess }]}>
                RÉPONSE
              </Text>
              <Text style={[styles.cardText, { color: colors.textPrimary }]}>
                {currentCard.back}
              </Text>
              <Text style={[styles.tapHint, { color: colors.textMuted }]}>
                {tr(
                  "Glisse → si tu savais, ← pour la revoir",
                  "Swipe → if you knew it, ← to review it",
                )}
              </Text>
            </Animated.View>
          </Animated.View>
        </GestureDetector>
      </View>

      <StudyCoachMarks
        visible={help.visible}
        title={tr("Réviser avec les flashcards", "Revising with flashcards")}
        marks={[
          {
            icon: "hand-left-outline",
            text: tr(
              "Touche le centre de la carte pour la retourner et voir la réponse.",
              "Tap the middle of the card to flip it and see the answer.",
            ),
          },
          {
            icon: "arrow-forward-circle-outline",
            text: tr(
              "Glisse de gauche à droite pour passer à la suivante (je savais).",
              "Swipe from left to right to go to the next card (I knew it).",
            ),
          },
          {
            icon: "arrow-back-circle-outline",
            text: tr(
              "Glisse vers la gauche pour la revoir plus tard.",
              "Swipe to the left to review it later.",
            ),
          },
        ]}
        onDismiss={help.close}
        testID="flashcards-help-overlay"
      />
    </GestureHandlerRootView>
  );
};

const CloseButton: React.FC<{ onClose: () => void }> = ({ onClose }) => {
  const { colors } = useTheme();
  return (
    <View style={styles.header}>
      <Pressable
        onPress={onClose}
        style={styles.closeBtn}
        accessibilityLabel="Fermer"
      >
        <Ionicons name="close" size={28} color={colors.textPrimary} />
      </Pressable>
      <View style={{ flex: 1 }} />
    </View>
  );
};

const styles = StyleSheet.create({
  container: {
    flex: 1,
    paddingTop: sp["4xl"],
  },
  header: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingHorizontal: sp.lg,
    paddingBottom: sp.sm,
  },
  closeBtn: {
    width: 40,
    height: 40,
    alignItems: "center",
    justifyContent: "center",
  },
  progress: {
    fontFamily: fontFamily.bodyMedium,
    fontSize: fontSize.base,
  },
  hints: {
    flexDirection: "row",
    justifyContent: "space-between",
    paddingHorizontal: sp["2xl"],
    marginTop: sp.lg,
  },
  hint: {
    flexDirection: "row",
    alignItems: "center",
    gap: sp.xs,
  },
  hintText: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.base,
  },
  cardArea: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
    paddingHorizontal: sp.xl,
  },
  cardWrapper: {
    width: SCREEN_WIDTH - sp.xl * 4,
    aspectRatio: 0.65,
  },
  card: {
    position: "absolute",
    width: "100%",
    height: "100%",
    borderRadius: borderRadius.xl,
    borderWidth: 2,
    padding: sp["3xl"],
    alignItems: "center",
    justifyContent: "center",
    shadowColor: "#000",
  },
  cardBack: {
    position: "absolute",
  },
  cardLabel: {
    position: "absolute",
    top: sp.lg,
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.xs,
    letterSpacing: 1,
  },
  cardText: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.lg,
    textAlign: "center",
    lineHeight: fontSize.lg * 1.5,
  },
  tapHint: {
    position: "absolute",
    bottom: sp.lg,
    left: sp.lg,
    right: sp.lg,
    textAlign: "center",
    fontFamily: fontFamily.bodyMedium,
    fontSize: fontSize.sm,
  },
  center: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
    gap: sp.md,
  },
  loadingText: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.base,
  },
  finishTitle: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize["2xl"],
    marginTop: sp.lg,
  },
  finishScore: {
    fontFamily: fontFamily.display,
    fontSize: fontSize["4xl"],
  },
  finishPct: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.lg,
  },
  finishActions: {
    gap: sp.md,
    marginTop: sp["3xl"],
    width: "80%",
  },
  finishBtn: {
    paddingVertical: sp.md,
    borderRadius: borderRadius.md,
    alignItems: "center",
  },
  finishBtnText: {
    fontFamily: fontFamily.bodyMedium,
    fontSize: fontSize.base,
    color: "#ffffff",
  },
});

export default FlashcardDeck;
