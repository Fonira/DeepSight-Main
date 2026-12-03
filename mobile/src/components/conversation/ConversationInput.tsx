/**
 * ConversationInput — champ de saisie du chat + dictée + envoi.
 *
 * Le micro dicte (DictationButton) : le texte transcrit s'ajoute au champ,
 * sans être envoyé. Affiche le nombre de questions posées sur la vidéo.
 */

import React from "react";
import { View, Text, TextInput, Pressable, StyleSheet } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { Ionicons } from "@expo/vector-icons";
import { useTheme } from "../../contexts/ThemeContext";
import { sp, borderRadius } from "../../theme/spacing";
import { fontFamily, fontSize } from "../../theme/typography";
import { palette } from "../../theme/colors";
import { PasteLinkButton } from "../shared/PasteLinkButton";
import { DictationButton } from "./DictationButton";

interface ConversationInputProps {
  inputText: string;
  setInputText: (text: string) => void;
  onSend: () => void;
  /** Texte dicté : ajouté au brouillon par le parent. */
  onDictated: (text: string) => void;
  /** Démarre la dictée à l'ouverture (micro de la barre « Pose une question »). */
  startDictation?: boolean;
  isLoading: boolean;
  quotaText: string;
  /** Pas de chat possible (aucune analyse). */
  textDisabled?: boolean;
}

export const ConversationInput: React.FC<ConversationInputProps> = ({
  inputText,
  setInputText,
  onSend,
  onDictated,
  startDictation = false,
  isLoading,
  quotaText,
  textDisabled = false,
}) => {
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const canSend = inputText.trim().length > 0 && !isLoading && !textDisabled;

  const placeholder = textDisabled
    ? "Ouvre une analyse pour poser une question"
    : "Pose une question ou dicte-la...";

  return (
    <View
      style={[
        styles.inputWrapper,
        // Edge-to-edge: l'input gère son propre bottom safe area car
        // ConversationScreen ne pad plus.
        { paddingBottom: Math.max(insets.bottom, sp.sm) },
      ]}
    >
      <View
        style={[
          styles.inputRow,
          { backgroundColor: colors.bgCard, borderColor: colors.border },
        ]}
      >
        <PasteLinkButton onPaste={setInputText} />
        <TextInput
          value={inputText}
          onChangeText={setInputText}
          editable={!textDisabled}
          placeholder={placeholder}
          placeholderTextColor={colors.textMuted}
          style={[styles.textInput, { color: colors.textPrimary }]}
          multiline
          maxLength={500}
          returnKeyType="send"
          onSubmitEditing={onSend}
          blurOnSubmit={false}
          accessibilityLabel="Champ de message"
        />
        <DictationButton
          onText={onDictated}
          autoStart={startDictation}
          disabled={textDisabled}
        />
        <Pressable
          onPress={onSend}
          disabled={!canSend}
          style={[
            styles.sendButton,
            { backgroundColor: canSend ? palette.indigo : colors.bgElevated },
          ]}
          accessibilityLabel="Envoyer"
          accessibilityRole="button"
        >
          <Ionicons
            name="send"
            size={18}
            color={canSend ? "#ffffff" : colors.textMuted}
          />
        </Pressable>
      </View>
      <Text style={[styles.quotaText, { color: colors.textMuted }]}>
        {quotaText}
      </Text>
    </View>
  );
};

const styles = StyleSheet.create({
  inputWrapper: {
    paddingHorizontal: sp.lg,
    paddingBottom: sp.sm,
    paddingTop: sp.sm,
  },
  inputRow: {
    flexDirection: "row",
    alignItems: "flex-end",
    borderRadius: borderRadius.xl,
    borderWidth: 1,
    paddingLeft: sp.lg,
    paddingRight: sp.xs,
    paddingVertical: sp.xs,
    gap: sp.xs,
  },
  textInput: {
    flex: 1,
    fontFamily: fontFamily.body,
    fontSize: fontSize.sm,
    maxHeight: 100,
    paddingVertical: sp.sm,
  },
  sendButton: {
    width: 36,
    height: 36,
    borderRadius: 18,
    alignItems: "center",
    justifyContent: "center",
  },
  quotaText: {
    fontFamily: fontFamily.body,
    fontSize: fontSize["2xs"],
    textAlign: "center",
    marginTop: sp.xs,
  },
});

export default ConversationInput;
