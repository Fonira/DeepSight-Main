/**
 * StreamingOverlay — écran de progression d'une analyse.
 *
 * Piloté par le suivi global (analysisTasksStore + AnalysisTaskRunner) : il
 * n'interroge plus le serveur lui-même. Quitter cet écran n'arrête donc pas
 * le suivi, et l'analyse continue côté serveur même app fermée (notification
 * push à la fin). L'écran le dit, et propose « Continuer en arrière-plan ».
 *
 * La progression affichée suit une courbe douce (le serveur annonce peu
 * d'étapes) et ne dépasse 98 % qu'à la vraie fin.
 */

import React, { useEffect, useRef, useCallback, useState } from "react";
import { View, Text, Pressable, Image, StyleSheet, Alert } from "react-native";
import Animated, {
  useSharedValue,
  useAnimatedStyle,
  useAnimatedProps,
  withRepeat,
  withTiming,
  runOnJS,
  cancelAnimation,
  Easing,
} from "react-native-reanimated";
import Svg, { Circle } from "react-native-svg";
import { Ionicons } from "@expo/vector-icons";
import { useTheme } from "../../contexts/ThemeContext";
import { useLanguage } from "../../contexts/LanguageContext";
import { usePushPermissionPrompt } from "../../hooks/usePushPermissionPrompt";
import { sp, borderRadius } from "../../theme/spacing";
import { fontFamily, fontSize } from "../../theme/typography";
import { palette } from "../../theme/colors";

const AnimatedCircle = Animated.createAnimatedComponent(Circle);

// DeepSight spinner assets — wheel only (cosmic background removed to avoid double-logo overlay)
const SPINNER_WHEEL = require("../../../assets/images/spinner-wheel.jpg");

export type OverlayStatus = "running" | "completed" | "failed";

interface StreamingOverlayProps {
  /** Progression réelle annoncée par le serveur (0-100). */
  progress: number;
  status: OverlayStatus;
  /** Message d'échec (status "failed"). */
  errorMessage?: string;
  /** Appelé après l'animation de fin (status "completed"). */
  onComplete: () => void;
  /** Quitter l'écran : l'analyse continue. */
  onBackground: () => void;
  /** Annuler l'analyse côté serveur (après confirmation). */
  onCancel: () => void;
  /** Relancer l'analyse après un échec. */
  onRetry?: () => void;
  /** Espace réservé en bas (barre d'onglets). */
  bottomInset?: number;
}

interface StepConfig {
  fr: string;
  en: string;
  icon: keyof typeof Ionicons.glyphMap;
  targetProgress: number;
}

const STEPS: StepConfig[] = [
  {
    fr: "Connexion au serveur",
    en: "Connecting",
    icon: "cloud-outline",
    targetProgress: 5,
  },
  {
    fr: "Récupération des métadonnées",
    en: "Fetching the metadata",
    icon: "information-circle-outline",
    targetProgress: 15,
  },
  {
    fr: "Extraction de la transcription",
    en: "Extracting the transcript",
    icon: "document-text-outline",
    targetProgress: 40,
  },
  {
    fr: "Analyse IA en cours",
    en: "AI analysis in progress",
    icon: "sparkles-outline",
    targetProgress: 85,
  },
  {
    fr: "Terminé !",
    en: "Done!",
    icon: "checkmark-circle-outline",
    targetProgress: 100,
  },
];

// Spinner dimensions
const SPINNER_SIZE = 140;
const RING_SIZE = SPINNER_SIZE + 16;
const RING_STROKE = 3;
const RING_RADIUS = (RING_SIZE - RING_STROKE) / 2;
const RING_CIRCUMFERENCE = 2 * Math.PI * RING_RADIUS;

// Fake progress curve — fast at start, slows down, climbs to 98% before real completion lands
const FAKE_PROGRESS_TIMELINE = [
  { time: 0, progress: 2 },
  { time: 1500, progress: 8 },
  { time: 3000, progress: 15 },
  { time: 5000, progress: 22 },
  { time: 8000, progress: 32 },
  { time: 12000, progress: 42 },
  { time: 18000, progress: 55 },
  { time: 25000, progress: 65 },
  { time: 35000, progress: 73 },
  { time: 50000, progress: 80 },
  { time: 70000, progress: 85 },
  { time: 90000, progress: 88 },
  { time: 110000, progress: 91 },
  { time: 130000, progress: 93 },
  { time: 160000, progress: 95 },
  { time: 200000, progress: 97 },
  { time: 260000, progress: 98 },
];

export function getFakeProgress(elapsedMs: number): number {
  for (let i = FAKE_PROGRESS_TIMELINE.length - 1; i >= 0; i--) {
    if (elapsedMs >= FAKE_PROGRESS_TIMELINE[i].time) {
      if (i === FAKE_PROGRESS_TIMELINE.length - 1) {
        return FAKE_PROGRESS_TIMELINE[i].progress;
      }
      // Interpolate between this point and the next
      const current = FAKE_PROGRESS_TIMELINE[i];
      const next = FAKE_PROGRESS_TIMELINE[i + 1];
      const ratio = (elapsedMs - current.time) / (next.time - current.time);
      return current.progress + (next.progress - current.progress) * ratio;
    }
  }
  return 0;
}

function getActiveStep(progress: number): number {
  for (let i = STEPS.length - 1; i >= 0; i--) {
    if (progress >= STEPS[i].targetProgress) return i;
  }
  return 0;
}

const MOTIVATIONAL_MESSAGES: Array<[string, string]> = [
  ["Patience, la qualité prend du temps...", "Quality takes a little time..."],
  ["Analyse approfondie en cours...", "In-depth analysis in progress..."],
  ["Extraction des points clés...", "Extracting the key points..."],
  ["Évaluation de la fiabilité...", "Assessing reliability..."],
  ["Structuration du résumé...", "Structuring the summary..."],
  ["Vérification des sources...", "Checking the sources..."],
];

export const StreamingOverlay: React.FC<StreamingOverlayProps> = ({
  progress,
  status,
  errorMessage,
  onComplete,
  onBackground,
  onCancel,
  onRetry,
  bottomInset = 0,
}) => {
  const { colors } = useTheme();
  const { tr } = useLanguage();
  const push = usePushPermissionPrompt();
  const animProgress = useSharedValue(0);
  const fadeAnim = useSharedValue(1);
  const scaleAnim = useSharedValue(1);
  const wheelRotation = useSharedValue(0);

  const [displayProgress, setDisplayProgress] = useState(0);
  const [messageIndex, setMessageIndex] = useState(0);
  const [isCompleted, setIsCompleted] = useState(false);

  const startTimeRef = useRef(Date.now());
  const realProgressRef = useRef(progress);
  realProgressRef.current = progress;
  const completedRef = useRef(false);
  const onCompleteRef = useRef(onComplete);
  onCompleteRef.current = onComplete;

  const isRunning = status === "running";

  // Roue : tourne seulement pendant l'analyse.
  useEffect(() => {
    if (!isRunning) {
      cancelAnimation(wheelRotation);
      return;
    }
    wheelRotation.value = withRepeat(
      withTiming(360, { duration: 5000, easing: Easing.linear }),
      -1,
      false,
    );
    return () => cancelAnimation(wheelRotation);
  }, [isRunning, wheelRotation]);

  // Messages tournants
  useEffect(() => {
    if (!isRunning) return;
    const interval = setInterval(() => {
      setMessageIndex((prev) => (prev + 1) % MOTIVATIONAL_MESSAGES.length);
    }, 4000);
    return () => clearInterval(interval);
  }, [isRunning]);

  const updateProgress = useCallback(
    (value: number) => {
      setDisplayProgress(Math.round(value));
      animProgress.value = withTiming(value / 100, {
        duration: 800,
        easing: Easing.out(Easing.cubic),
      });
    },
    [animProgress],
  );

  // Progression affichée : la plus haute entre la courbe et le serveur,
  // plafonnée à 98 % jusqu'à la vraie fin.
  useEffect(() => {
    if (!isRunning) return;
    const tick = () => {
      const elapsed = Date.now() - startTimeRef.current;
      const effective = Math.max(
        getFakeProgress(elapsed),
        realProgressRef.current,
      );
      updateProgress(Math.min(effective, 98));
    };
    tick();
    const interval = setInterval(tick, 500);
    return () => clearInterval(interval);
  }, [isRunning, updateProgress]);

  // Fin : 100 %, petite célébration, puis l'écran affiche l'analyse.
  useEffect(() => {
    if (status !== "completed" || completedRef.current) return;
    completedRef.current = true;
    setIsCompleted(true);
    updateProgress(100);
    const timer = setTimeout(() => {
      fadeAnim.value = withTiming(0, { duration: 400 });
      scaleAnim.value = withTiming(0.9, { duration: 400 }, () => {
        runOnJS(onCompleteRef.current)();
      });
    }, 1000);
    return () => clearTimeout(timer);
  }, [status, updateProgress, fadeAnim, scaleAnim]);

  const confirmCancel = useCallback(() => {
    Alert.alert(
      tr("Annuler l'analyse ?", "Cancel the analysis?"),
      tr(
        "L'analyse sera arrêtée. Pour la garder, choisis plutôt « Continuer en arrière-plan ».",
        "The analysis will stop. To keep it, choose “Continue in the background” instead.",
      ),
      [
        { text: tr("Non", "No"), style: "cancel" },
        {
          text: tr("Annuler l'analyse", "Cancel the analysis"),
          style: "destructive",
          onPress: onCancel,
        },
      ],
    );
  }, [onCancel, tr]);

  const activeStep = getActiveStep(displayProgress);

  const containerStyle = useAnimatedStyle(() => ({
    opacity: fadeAnim.value,
    transform: [{ scale: scaleAnim.value }],
  }));

  const ringProps = useAnimatedProps(() => ({
    strokeDashoffset: RING_CIRCUMFERENCE * (1 - animProgress.value),
  }));

  const wheelStyle = useAnimatedStyle(() => ({
    transform: [{ rotate: `${wheelRotation.value}deg` }],
  }));

  // ── Échec ──────────────────────────────────────────────────────────────
  if (status === "failed") {
    return (
      <View
        style={[
          styles.overlay,
          { backgroundColor: colors.bgPrimary, paddingBottom: bottomInset },
        ]}
        testID="streaming-overlay-failed"
      >
        <Ionicons
          name="alert-circle-outline"
          size={64}
          color={palette.red ?? "#ef4444"}
        />
        <Text style={[styles.errorTitle, { color: colors.textPrimary }]}>
          {tr("Analyse échouée", "Analysis failed")}
        </Text>
        <Text style={[styles.errorMessage, { color: colors.textSecondary }]}>
          {errorMessage ||
            tr(
              "L'analyse a échoué. Réessaie dans un instant.",
              "The analysis failed. Try again in a moment.",
            )}
        </Text>
        {onRetry ? (
          <Pressable
            onPress={onRetry}
            style={[
              styles.primaryButton,
              { backgroundColor: colors.accentPrimary },
            ]}
            accessibilityRole="button"
            testID="streaming-overlay-retry"
          >
            <Text style={styles.primaryButtonText}>
              {tr("Relancer l'analyse", "Start again")}
            </Text>
          </Pressable>
        ) : null}
        <Pressable
          onPress={onBackground}
          style={styles.linkButton}
          accessibilityRole="button"
        >
          <Text style={[styles.linkButtonText, { color: colors.textTertiary }]}>
            {tr("Retour", "Back")}
          </Text>
        </Pressable>
      </View>
    );
  }

  return (
    <Animated.View
      style={[
        styles.overlay,
        { backgroundColor: colors.bgPrimary, paddingBottom: bottomInset },
        containerStyle,
      ]}
      testID="streaming-overlay"
    >
      {/* DeepSight Spinner + Progress Ring */}
      <View style={styles.spinnerWrapper}>
        <Svg width={RING_SIZE} height={RING_SIZE} style={styles.progressRing}>
          <Circle
            cx={RING_SIZE / 2}
            cy={RING_SIZE / 2}
            r={RING_RADIUS}
            stroke={colors.border}
            strokeWidth={RING_STROKE}
            fill="none"
            opacity={0.4}
          />
          <AnimatedCircle
            cx={RING_SIZE / 2}
            cy={RING_SIZE / 2}
            r={RING_RADIUS}
            stroke={isCompleted ? palette.green : colors.accentPrimary}
            strokeWidth={RING_STROKE}
            fill="none"
            strokeDasharray={RING_CIRCUMFERENCE}
            animatedProps={ringProps}
            strokeLinecap="round"
            rotation="-90"
            origin={`${RING_SIZE / 2}, ${RING_SIZE / 2}`}
          />
        </Svg>

        <Animated.View style={[styles.spinnerImageWrapper, wheelStyle]}>
          <Image
            source={SPINNER_WHEEL}
            style={styles.spinnerWheel}
            resizeMode="cover"
          />
        </Animated.View>

        <View style={styles.percentageContainer}>
          <Text style={styles.progressText}>{displayProgress}%</Text>
        </View>
      </View>

      <Text style={[styles.motivationalText, { color: colors.textTertiary }]}>
        {isCompleted
          ? tr("Analyse terminée !", "Analysis complete!")
          : tr(...MOTIVATIONAL_MESSAGES[messageIndex])}
      </Text>

      {/* Steps */}
      <View style={styles.stepsContainer}>
        {STEPS.map((step, index) => {
          const isStepComplete = index < activeStep;
          const isActive = index === activeStep;

          let iconColor = colors.textMuted;
          let textColor = colors.textMuted;
          if (isStepComplete || (isCompleted && index === STEPS.length - 1)) {
            iconColor = palette.green;
            textColor = palette.green;
          } else if (isActive) {
            iconColor = palette.indigo;
            textColor = colors.textPrimary;
          }

          return (
            <View key={step.fr} style={styles.stepRow}>
              <Ionicons
                name={
                  isStepComplete || (isCompleted && index === STEPS.length - 1)
                    ? "checkmark-circle"
                    : step.icon
                }
                size={18}
                color={iconColor}
              />
              <Text
                style={[
                  styles.stepLabel,
                  { color: textColor },
                  isActive && styles.stepLabelActive,
                ]}
              >
                {tr(step.fr, step.en)}
              </Text>
              {isActive && !isCompleted && (
                <View
                  style={[
                    styles.activeDot,
                    { backgroundColor: palette.indigo },
                  ]}
                />
              )}
            </View>
          );
        })}
      </View>

      {!isCompleted && (
        <>
          {/* L'analyse continue sans l'utilisateur */}
          <View
            style={[
              styles.backgroundNote,
              {
                backgroundColor: colors.bgElevated,
                borderColor: colors.border,
              },
            ]}
            testID="streaming-overlay-background-note"
          >
            <Ionicons name="time-outline" size={18} color={palette.gold} />
            <Text
              style={[
                styles.backgroundNoteText,
                { color: colors.textSecondary },
              ]}
            >
              {push.state === "granted"
                ? tr(
                    "Tu peux quitter cet écran ou fermer l'app : l'analyse continue et on te prévient dès qu'elle est prête.",
                    "You can leave this screen or close the app: the analysis keeps going and we'll notify you when it's ready.",
                  )
                : tr(
                    "Tu peux quitter cet écran : l'analyse continue et t'attendra dans ta bibliothèque.",
                    "You can leave this screen: the analysis keeps going and will wait for you in your library.",
                  )}
            </Text>
          </View>

          {push.state === "askable" || push.state === "blocked" ? (
            <Pressable
              onPress={push.enable}
              style={styles.linkButton}
              accessibilityRole="button"
              testID="streaming-overlay-enable-push"
            >
              <Ionicons
                name="notifications-outline"
                size={16}
                color={palette.gold}
              />
              <Text style={[styles.linkButtonText, { color: palette.gold }]}>
                {push.state === "blocked"
                  ? tr(
                      "Activer les notifications dans les Réglages",
                      "Turn on notifications in Settings",
                    )
                  : tr(
                      "Me prévenir quand c'est prêt",
                      "Notify me when it's ready",
                    )}
              </Text>
            </Pressable>
          ) : null}

          <Pressable
            onPress={onBackground}
            style={[
              styles.primaryButton,
              { backgroundColor: colors.accentPrimary },
            ]}
            accessibilityRole="button"
            testID="streaming-overlay-background"
          >
            <Text style={styles.primaryButtonText}>
              {tr("Continuer en arrière-plan", "Continue in the background")}
            </Text>
          </Pressable>

          <Pressable
            onPress={confirmCancel}
            style={styles.linkButton}
            accessibilityRole="button"
            testID="streaming-overlay-cancel"
          >
            <Text
              style={[styles.linkButtonText, { color: colors.textTertiary }]}
            >
              {tr("Annuler l'analyse", "Cancel the analysis")}
            </Text>
          </Pressable>
        </>
      )}
    </Animated.View>
  );
};

const styles = StyleSheet.create({
  overlay: {
    ...StyleSheet.absoluteFillObject,
    alignItems: "center",
    justifyContent: "center",
    zIndex: 10,
    paddingHorizontal: sp["2xl"],
  },
  spinnerWrapper: {
    width: RING_SIZE,
    height: RING_SIZE,
    alignItems: "center",
    justifyContent: "center",
  },
  progressRing: {
    position: "absolute",
  },
  spinnerImageWrapper: {
    position: "absolute",
    width: SPINNER_SIZE,
    height: SPINNER_SIZE,
    borderRadius: SPINNER_SIZE / 2,
    overflow: "hidden",
  },
  spinnerWheel: {
    width: SPINNER_SIZE,
    height: SPINNER_SIZE,
    borderRadius: SPINNER_SIZE / 2,
    opacity: 1,
  },
  percentageContainer: {
    position: "absolute",
    alignItems: "center",
    justifyContent: "center",
    width: SPINNER_SIZE,
    height: SPINNER_SIZE,
  },
  progressText: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize["3xl"],
    color: "#ffffff",
    textShadowColor: "rgba(0, 0, 0, 0.8)",
    textShadowOffset: { width: 0, height: 1 },
    textShadowRadius: 6,
  },
  motivationalText: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.sm,
    marginTop: sp.md,
    marginBottom: sp.xl,
    textAlign: "center",
    minHeight: 20,
  },
  stepsContainer: {
    width: "100%",
    gap: sp.md,
  },
  stepRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: sp.md,
  },
  stepLabel: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.sm,
    flex: 1,
  },
  stepLabelActive: {
    fontFamily: fontFamily.bodyMedium,
  },
  activeDot: {
    width: 6,
    height: 6,
    borderRadius: 3,
  },
  backgroundNote: {
    flexDirection: "row",
    alignItems: "flex-start",
    gap: sp.sm,
    marginTop: sp.xl,
    padding: sp.md,
    borderRadius: borderRadius.lg,
    borderWidth: 1,
    width: "100%",
  },
  backgroundNoteText: {
    flex: 1,
    fontFamily: fontFamily.body,
    fontSize: fontSize.sm,
    lineHeight: fontSize.sm * 1.45,
  },
  primaryButton: {
    marginTop: sp.lg,
    paddingVertical: sp.md,
    paddingHorizontal: sp["2xl"],
    borderRadius: borderRadius.full,
    alignSelf: "stretch",
    alignItems: "center",
  },
  primaryButtonText: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.base,
    color: "#ffffff",
  },
  linkButton: {
    flexDirection: "row",
    alignItems: "center",
    gap: sp.xs,
    marginTop: sp.sm,
    paddingVertical: sp.sm,
  },
  linkButtonText: {
    fontFamily: fontFamily.bodyMedium,
    fontSize: fontSize.sm,
  },
  errorTitle: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.xl,
    marginTop: sp.lg,
    textAlign: "center",
  },
  errorMessage: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.sm,
    textAlign: "center",
    marginTop: sp.sm,
    lineHeight: fontSize.sm * 1.5,
  },
});

export default StreamingOverlay;
