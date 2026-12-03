// mobile/src/components/tutor/TutorVideoRow.tsx
//
// Ligne de la liste « Tes vidéos » de l'onglet Tuteur : miniature, titre,
// progression, et trois raccourcis (Flashcards, Quiz, Dialogue).
// Mémorisée : les callbacks reçoivent l'id, la liste passe des fonctions
// stables (pas de lambda par ligne).

import React from "react";
import { View, Text, Pressable, StyleSheet } from "react-native";
import { Image } from "expo-image";
import { Ionicons } from "@expo/vector-icons";
import { useTheme } from "@/contexts/ThemeContext";
import { sp, borderRadius } from "@/theme/spacing";
import { fontFamily, fontSize } from "@/theme/typography";
import { palette } from "@/theme/colors";
import type { ReviseMode } from "@/utils/appRoutes";

interface TutorVideoRowProps {
  id: string;
  title: string;
  thumbnail?: string;
  progressText: string | null;
  dialogueLocked: boolean;
  labels: { flashcards: string; quiz: string; dialogue: string };
  onOpen: (id: string) => void;
  onExercise: (id: string, mode: ReviseMode) => void;
}

const TutorVideoRowComponent: React.FC<TutorVideoRowProps> = ({
  id,
  title,
  thumbnail,
  progressText,
  dialogueLocked,
  labels,
  onOpen,
  onExercise,
}) => {
  const { colors } = useTheme();

  return (
    <View
      style={[
        styles.card,
        { backgroundColor: colors.bgElevated, borderColor: colors.border },
      ]}
    >
      <Pressable
        onPress={() => onOpen(id)}
        style={styles.main}
        accessibilityRole="button"
        accessibilityLabel={title}
        testID={`tutor-video-${id}`}
      >
        {thumbnail ? (
          <Image
            source={{ uri: thumbnail }}
            style={styles.thumb}
            contentFit="cover"
            recyclingKey={id}
            transition={120}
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
        <View style={styles.info}>
          <Text
            style={[styles.title, { color: colors.textPrimary }]}
            numberOfLines={2}
          >
            {title}
          </Text>
          {progressText ? (
            <Text
              style={[styles.progress, { color: colors.textTertiary }]}
              numberOfLines={1}
            >
              {progressText}
            </Text>
          ) : null}
        </View>
      </Pressable>

      <View style={styles.actions}>
        <ActionChip
          icon="albums-outline"
          label={labels.flashcards}
          onPress={() => onExercise(id, "flashcards")}
        />
        <ActionChip
          icon="help-circle-outline"
          label={labels.quiz}
          onPress={() => onExercise(id, "quiz")}
        />
        <ActionChip
          icon={dialogueLocked ? "lock-closed" : "school-outline"}
          label={labels.dialogue}
          onPress={() => onExercise(id, "dialogue")}
        />
      </View>
    </View>
  );
};

const ActionChip: React.FC<{
  icon: keyof typeof Ionicons.glyphMap;
  label: string;
  onPress: () => void;
}> = ({ icon, label, onPress }) => {
  const { colors } = useTheme();
  return (
    <Pressable
      onPress={onPress}
      style={({ pressed }) => [
        styles.chip,
        {
          borderColor: colors.border,
          backgroundColor: pressed ? palette.gold + "26" : "transparent",
        },
      ]}
      accessibilityRole="button"
      accessibilityLabel={label}
      hitSlop={4}
    >
      <Ionicons name={icon} size={14} color={palette.gold} />
      <Text style={[styles.chipText, { color: colors.textSecondary }]}>
        {label}
      </Text>
    </Pressable>
  );
};

export const TutorVideoRow = React.memo(TutorVideoRowComponent);

const styles = StyleSheet.create({
  card: {
    borderRadius: borderRadius.lg,
    borderWidth: 1,
    padding: sp.md,
    gap: sp.md,
    marginBottom: sp.md,
  },
  main: {
    flexDirection: "row",
    alignItems: "center",
    gap: sp.md,
  },
  thumb: {
    width: 72,
    height: 44,
    borderRadius: borderRadius.sm,
  },
  thumbFallback: {
    alignItems: "center",
    justifyContent: "center",
  },
  info: {
    flex: 1,
    gap: 2,
  },
  title: {
    fontFamily: fontFamily.bodyMedium,
    fontSize: fontSize.sm,
  },
  progress: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.xs,
  },
  actions: {
    flexDirection: "row",
    gap: sp.sm,
  },
  chip: {
    flex: 1,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    gap: 4,
    paddingVertical: sp.sm,
    borderRadius: borderRadius.full,
    borderWidth: 1,
  },
  chipText: {
    fontFamily: fontFamily.bodyMedium,
    fontSize: fontSize.xs,
  },
});

export default TutorVideoRow;
