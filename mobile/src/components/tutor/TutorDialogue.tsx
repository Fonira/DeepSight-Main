// mobile/src/components/tutor/TutorDialogue.tsx
//
// Dialogue écrit avec le Tuteur sur une vidéo, en plein écran (écran de
// révision). Remplace l'ancien bottom-sheet ouvert depuis l'analyse.
//
// La session démarre au montage et se termine au démontage (best effort).
// Le concept travaillé est le titre de la vidéo (comme avant).

import React, { useEffect, useRef } from "react";
import {
  View,
  Pressable,
  StyleSheet,
  KeyboardAvoidingView,
  Platform,
} from "react-native";
import { Ionicons } from "@expo/vector-icons";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { useTheme } from "@/contexts/ThemeContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { sp } from "@/theme/spacing";
import { useTutor } from "./useTutor";
import { TutorMiniChat } from "./TutorMiniChat";

interface TutorDialogueProps {
  summaryId: number;
  videoTitle: string;
  onClose: () => void;
}

export const TutorDialogue: React.FC<TutorDialogueProps> = ({
  summaryId,
  videoTitle,
  onClose,
}) => {
  const { colors } = useTheme();
  const { tr } = useLanguage();
  const insets = useSafeAreaInsets();
  const tutor = useTutor();

  // Démarrage unique au montage.
  const startedRef = useRef(false);
  useEffect(() => {
    if (startedRef.current || !videoTitle) return;
    startedRef.current = true;
    void tutor.startSession({
      concept_term: videoTitle,
      concept_def: videoTitle,
      summary_id: summaryId,
      source_video_title: videoTitle,
    });
  }, [tutor, summaryId, videoTitle]);

  // Fin de session au démontage : on lit la dernière version de endSession,
  // qui dépend de sessionId.
  const endSessionRef = useRef(tutor.endSession);
  endSessionRef.current = tutor.endSession;
  const sessionIdRef = useRef(tutor.sessionId);
  sessionIdRef.current = tutor.sessionId;
  useEffect(
    () => () => {
      if (sessionIdRef.current) void endSessionRef.current();
    },
    [],
  );

  return (
    <KeyboardAvoidingView
      style={[
        styles.root,
        {
          backgroundColor: colors.bgPrimary,
          paddingTop: insets.top + sp.sm,
          paddingBottom: insets.bottom,
        },
      ]}
      behavior={Platform.OS === "ios" ? "padding" : undefined}
      testID="tutor-dialogue"
    >
      <View style={styles.topBar}>
        <Pressable
          onPress={onClose}
          hitSlop={12}
          style={styles.closeBtn}
          accessibilityRole="button"
          accessibilityLabel={tr("Fermer le dialogue", "Close the dialogue")}
        >
          <Ionicons name="close" size={26} color={colors.textPrimary} />
        </Pressable>
      </View>
      <TutorMiniChat
        conceptTerm={videoTitle}
        messages={tutor.messages}
        loading={tutor.loading}
        error={tutor.error}
        onSubmit={tutor.submitTextTurn}
      />
    </KeyboardAvoidingView>
  );
};

const styles = StyleSheet.create({
  root: {
    flex: 1,
  },
  topBar: {
    flexDirection: "row",
    paddingHorizontal: sp.md,
    paddingBottom: sp.sm,
  },
  closeBtn: {
    width: 40,
    height: 40,
    alignItems: "center",
    justifyContent: "center",
  },
});

export default TutorDialogue;
