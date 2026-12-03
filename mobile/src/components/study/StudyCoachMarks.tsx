// mobile/src/components/study/StudyCoachMarks.tsx
//
// Mode d'emploi d'un exercice de révision (flashcards, quiz) : une carte par
// dessus l'exercice, affichée à la première utilisation puis rouvrable avec
// le bouton « ? » de l'en-tête. Le drapeau « déjà vu » est gardé dans
// AsyncStorage (une clé par exercice).

import React, { useCallback, useEffect, useState } from "react";
import { View, Text, Pressable, StyleSheet } from "react-native";
import { Ionicons } from "@expo/vector-icons";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { useTheme } from "@/contexts/ThemeContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { sp, borderRadius } from "@/theme/spacing";
import { fontFamily, fontSize } from "@/theme/typography";
import { palette } from "@/theme/colors";

export const FLASHCARDS_HELP_KEY = "deepsight_flashcards_help_seen";
export const QUIZ_HELP_KEY = "deepsight_quiz_help_seen";

export interface CoachMark {
  icon: keyof typeof Ionicons.glyphMap;
  text: string;
}

/**
 * Affichage du mode d'emploi : visible à la première utilisation (clé absente),
 * puis seulement quand on le rouvre. `ready` : contenu de l'exercice chargé.
 */
export function useStudyHelp(storageKey: string, ready: boolean) {
  const [visible, setVisible] = useState(false);
  const [checked, setChecked] = useState(false);

  useEffect(() => {
    if (!ready || checked) return;
    let active = true;
    AsyncStorage.getItem(storageKey)
      .then((seen) => {
        if (active && !seen) setVisible(true);
      })
      .catch(() => {
        // Stockage indisponible : on n'insiste pas.
      })
      .finally(() => {
        if (active) setChecked(true);
      });
    return () => {
      active = false;
    };
  }, [ready, checked, storageKey]);

  const open = useCallback(() => setVisible(true), []);
  const close = useCallback(() => {
    setVisible(false);
    AsyncStorage.setItem(storageKey, "1").catch(() => undefined);
  }, [storageKey]);

  return { visible, open, close };
}

interface StudyCoachMarksProps {
  visible: boolean;
  title: string;
  marks: CoachMark[];
  onDismiss: () => void;
  testID?: string;
}

export const StudyCoachMarks: React.FC<StudyCoachMarksProps> = ({
  visible,
  title,
  marks,
  onDismiss,
  testID = "study-coach-marks",
}) => {
  const { colors } = useTheme();
  const { tr } = useLanguage();
  if (!visible) return null;

  return (
    <View style={styles.backdrop} testID={testID}>
      <View
        style={[
          styles.card,
          { backgroundColor: colors.bgElevated, borderColor: colors.border },
        ]}
        accessibilityViewIsModal
      >
        <Text style={[styles.title, { color: colors.textPrimary }]}>
          {title}
        </Text>
        {marks.map((mark) => (
          <View key={mark.text} style={styles.row}>
            <View
              style={[
                styles.iconBubble,
                { backgroundColor: palette.gold + "1F" },
              ]}
            >
              <Ionicons name={mark.icon} size={24} color={palette.gold} />
            </View>
            <Text style={[styles.rowText, { color: colors.textPrimary }]}>
              {mark.text}
            </Text>
          </View>
        ))}
        <Pressable
          onPress={onDismiss}
          style={({ pressed }) => [
            styles.button,
            { backgroundColor: palette.gold, opacity: pressed ? 0.85 : 1 },
          ]}
          accessibilityRole="button"
          testID={`${testID}-ok`}
        >
          <Text style={styles.buttonText}>{tr("J'ai compris", "Got it")}</Text>
        </Pressable>
      </View>
    </View>
  );
};

/** Bouton « ? » de l'en-tête : rouvre le mode d'emploi. */
export const StudyHelpButton: React.FC<{
  onPress: () => void;
  testID?: string;
}> = ({ onPress, testID }) => {
  const { colors } = useTheme();
  const { tr } = useLanguage();
  return (
    <Pressable
      onPress={onPress}
      hitSlop={10}
      style={styles.helpBtn}
      accessibilityRole="button"
      accessibilityLabel={tr("Comment ça marche ?", "How does it work?")}
      testID={testID}
    >
      <Ionicons
        name="help-circle-outline"
        size={28}
        color={colors.textPrimary}
      />
    </Pressable>
  );
};

const styles = StyleSheet.create({
  backdrop: {
    ...StyleSheet.absoluteFillObject,
    backgroundColor: "rgba(0, 0, 0, 0.72)",
    alignItems: "center",
    justifyContent: "center",
    paddingHorizontal: sp.xl,
    zIndex: 50,
    elevation: 50,
  },
  card: {
    width: "100%",
    maxWidth: 420,
    borderRadius: borderRadius.xl,
    borderWidth: 1,
    padding: sp["2xl"],
    gap: sp.lg,
  },
  title: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.xl,
    textAlign: "center",
  },
  row: {
    flexDirection: "row",
    alignItems: "center",
    gap: sp.md,
  },
  iconBubble: {
    width: 48,
    height: 48,
    borderRadius: 24,
    alignItems: "center",
    justifyContent: "center",
  },
  rowText: {
    flex: 1,
    fontFamily: fontFamily.body,
    fontSize: fontSize.base,
    lineHeight: 22,
  },
  button: {
    marginTop: sp.sm,
    paddingVertical: sp.md,
    borderRadius: borderRadius.full,
    alignItems: "center",
  },
  buttonText: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.base,
    color: "#ffffff",
  },
  helpBtn: {
    width: 40,
    height: 40,
    alignItems: "center",
    justifyContent: "center",
  },
});

export default StudyCoachMarks;
