import React, {
  useState,
  useCallback,
  useEffect,
  useMemo,
  useRef,
} from "react";
import {
  View,
  TextInput,
  Text,
  Pressable,
  StyleSheet,
  ActivityIndicator,
  Keyboard,
} from "react-native";
import { LinearGradient } from "expo-linear-gradient";
import { Ionicons } from "@expo/vector-icons";
import * as Clipboard from "expo-clipboard";
import * as Haptics from "expo-haptics";
import { Image } from "expo-image";
import { router } from "expo-router";
import NetInfo from "@react-native-community/netinfo";
import { useTheme } from "@/contexts/ThemeContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { useAnalysisStore } from "@/stores/analysisStore";
import { videoApi } from "@/services/api";
import { normalizeVideoUrl } from "@/utils/urlNormalizer";
import { getYouTubeThumbnail } from "@/utils/formatters";
import { supportedPlatformsText } from "@/constants/platforms";
import { palette } from "@/theme/colors";
import { sp, borderRadius } from "@/theme/spacing";
import { fontFamily, fontSize } from "@/theme/typography";

interface URLInputProps {
  onOptionsPress: () => void;
}

/** À partir de cette longueur, un texte non reconnu affiche l'aide. */
const HINT_MIN_LENGTH = 8;

export const URLInput: React.FC<URLInputProps> = ({ onOptionsPress }) => {
  const { colors } = useTheme();
  const { tr } = useLanguage();
  const options = useAnalysisStore((s) => s.options);
  const startAnalysisAction = useAnalysisStore((s) => s.startAnalysis);
  const inputRef = useRef<TextInput>(null);

  const [url, setUrl] = useState("");
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [clipboardHasText, setClipboardHasText] = useState(false);

  // Vérifie l'hôte (liste blanche) et retire les paramètres de suivi.
  const video = useMemo(() => normalizeVideoUrl(url), [url]);
  const isValid = video !== null;
  const isTikTok = video?.platform === "tiktok";
  const thumbnailUri =
    video && video.platform === "youtube"
      ? getYouTubeThumbnail(video.videoId, "medium")
      : null;
  const showUnsupportedHint = !isValid && url.trim().length >= HINT_MIN_LENGTH;

  // Présence d'un texte dans le presse-papier, SANS le lire : lire le
  // presse-papier à l'ouverture déclenche l'alerte « Autoriser le collage »
  // d'iOS. Il n'est lu que sur appui de « Coller ».
  const checkClipboard = useCallback(async () => {
    try {
      setClipboardHasText(await Clipboard.hasStringAsync());
    } catch {
      setClipboardHasText(false);
    }
  }, []);

  useEffect(() => {
    checkClipboard();
  }, [checkClipboard]);

  const handlePaste = useCallback(async () => {
    try {
      const text = (await Clipboard.getStringAsync()).trim();
      if (!text) return;
      setUrl(text);
      setError(null);
      Haptics.selectionAsync();
    } catch {
      // Accès refusé : l'utilisateur peut coller à la main.
    }
  }, []);

  const handleChangeText = useCallback((text: string) => {
    setUrl(text);
    setError(null);
  }, []);

  const handleAnalyze = useCallback(async () => {
    if (!video || isAnalyzing) return;

    Keyboard.dismiss();

    const netState = await NetInfo.fetch();
    if (!netState.isConnected) {
      setError(
        tr(
          "Pas de connexion internet. Vérifie ton réseau.",
          "No internet connection. Check your network.",
        ),
      );
      return;
    }

    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium);
    setIsAnalyzing(true);
    setError(null);

    try {
      const response = await videoApi.analyze({
        url: video.canonicalUrl,
        mode: options.mode,
        language: options.language,
        category: "auto",
      });

      const taskId = response.task_id;
      if (!taskId) throw new Error("Pas de task_id retourné");

      startAnalysisAction(taskId);
      setUrl("");
      router.push({
        pathname: "/(tabs)/analysis/[id]",
        params: { id: taskId },
      });
    } catch (err: unknown) {
      const message =
        err instanceof Error
          ? err.message
          : tr("Erreur lors de l'analyse", "Analysis error");
      setError(message);
    } finally {
      setIsAnalyzing(false);
    }
  }, [video, isAnalyzing, options, startAnalysisAction, tr]);

  const canAnalyze = isValid && !isAnalyzing;
  const platformsText = supportedPlatformsText(tr);

  return (
    <View style={styles.wrapper}>
      {/* Main input row */}
      <View
        style={[
          styles.inputContainer,
          {
            backgroundColor: colors.glassBg,
            borderColor: isValid
              ? isTikTok
                ? "#06b6d4"
                : palette.indigo
              : showUnsupportedHint
                ? colors.accentError
                : colors.glassBorder,
          },
        ]}
      >
        <Ionicons
          name="link-outline"
          size={20}
          color={isValid ? palette.indigo : colors.textMuted}
          style={styles.linkIcon}
        />

        <TextInput
          ref={inputRef}
          style={[styles.input, { color: colors.textPrimary }]}
          placeholder={tr("Colle le lien d'une vidéo", "Paste a video link")}
          placeholderTextColor={colors.textMuted}
          value={url}
          onChangeText={handleChangeText}
          autoCapitalize="none"
          autoCorrect={false}
          keyboardType="url"
          returnKeyType="go"
          onSubmitEditing={canAnalyze ? handleAnalyze : undefined}
          onFocus={checkClipboard}
          accessibilityLabel={tr(
            `Lien d'une vidéo ${platformsText}`,
            `Link to a ${platformsText} video`,
          )}
          testID="url-input"
        />

        {/* Clipboard paste button */}
        {clipboardHasText && !url && (
          <Pressable
            onPress={handlePaste}
            style={[styles.pasteButton, { backgroundColor: colors.bgElevated }]}
            accessibilityLabel={tr(
              "Coller le lien du presse-papier",
              "Paste the link from the clipboard",
            )}
            testID="url-input-paste"
          >
            <Text style={[styles.pasteText, { color: palette.indigo }]}>
              {tr("Coller", "Paste")}
            </Text>
          </Pressable>
        )}

        {/* Analyze button */}
        <Pressable
          onPress={handleAnalyze}
          disabled={!canAnalyze}
          style={styles.analyzeButton}
          accessibilityLabel={tr("Analyser la vidéo", "Analyse the video")}
          testID="url-input-analyze"
        >
          <LinearGradient
            colors={
              canAnalyze
                ? [palette.indigo, palette.violet]
                : [colors.bgTertiary, colors.bgTertiary]
            }
            start={{ x: 0, y: 0 }}
            end={{ x: 1, y: 0 }}
            style={[
              styles.analyzeGradient,
              !canAnalyze && styles.analyzeDisabled,
            ]}
          >
            {isAnalyzing ? (
              <ActivityIndicator size="small" color="#ffffff" />
            ) : (
              <Text
                style={[
                  styles.analyzeText,
                  { color: canAnalyze ? "#ffffff" : colors.textMuted },
                ]}
              >
                {tr("Analyser", "Analyse")}
              </Text>
            )}
          </LinearGradient>
        </Pressable>
      </View>

      {/* Mini preview when URL is valid */}
      {video && (
        <View
          style={[
            styles.preview,
            {
              backgroundColor: colors.bgSecondary,
              borderColor: colors.border,
            },
          ]}
        >
          {thumbnailUri ? (
            <Image
              source={{ uri: thumbnailUri }}
              style={styles.previewThumbnail}
              contentFit="cover"
              transition={200}
            />
          ) : (
            <View style={[styles.previewThumbnail, styles.platformIconBox]}>
              <Ionicons
                name={isTikTok ? "musical-notes" : "logo-youtube"}
                size={18}
                color={isTikTok ? "#06b6d4" : "#FF0000"}
              />
            </View>
          )}
          <View style={styles.previewMeta}>
            <View
              style={[
                styles.platformBadge,
                {
                  backgroundColor: isTikTok
                    ? "rgba(6,182,212,0.15)"
                    : "rgba(255,0,0,0.10)",
                },
              ]}
            >
              <Text
                style={[
                  styles.platformBadgeText,
                  { color: isTikTok ? "#06b6d4" : "#FF0000" },
                ]}
              >
                {isTikTok ? "🎵 TikTok" : "▶ YouTube"}
              </Text>
            </View>
            <Text
              style={[styles.previewId, { color: colors.textTertiary }]}
              numberOfLines={1}
            >
              {video.videoId}
            </Text>
          </View>
        </View>
      )}

      {/* Lien non reconnu */}
      {showUnsupportedHint && !error && (
        <Text
          style={[styles.error, { color: colors.textTertiary }]}
          testID="url-input-unsupported"
        >
          {tr(
            `Ce lien n'est pas une vidéo ${platformsText} reconnue.`,
            `This link is not a recognised ${platformsText} video.`,
          )}
        </Text>
      )}

      {/* Error message */}
      {error && (
        <Text style={[styles.error, { color: colors.accentError }]}>
          {error}
        </Text>
      )}

      {/* Options link */}
      <Pressable onPress={onOptionsPress} style={styles.optionsLink}>
        <Text style={[styles.optionsText, { color: colors.textTertiary }]}>
          {tr("Options avancées", "Advanced options")}
        </Text>
        <Ionicons
          name="chevron-forward"
          size={14}
          color={colors.textTertiary}
        />
      </Pressable>
    </View>
  );
};

const styles = StyleSheet.create({
  wrapper: {
    marginBottom: sp.lg,
  },
  inputContainer: {
    flexDirection: "row",
    alignItems: "center",
    borderWidth: 1,
    borderRadius: borderRadius.lg,
    paddingLeft: sp.md,
    minHeight: 52,
    overflow: "hidden",
  },
  linkIcon: {
    marginRight: sp.sm,
  },
  input: {
    flex: 1,
    fontFamily: fontFamily.body,
    fontSize: fontSize.base,
    paddingVertical: sp.md,
  },
  pasteButton: {
    paddingHorizontal: sp.md,
    paddingVertical: sp.sm,
    borderRadius: borderRadius.sm,
    marginRight: sp.sm,
  },
  pasteText: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.sm,
  },
  analyzeButton: {
    alignSelf: "stretch",
  },
  analyzeGradient: {
    paddingHorizontal: sp.xl,
    justifyContent: "center",
    alignItems: "center",
    flex: 1,
    minWidth: 100,
  },
  analyzeDisabled: {
    opacity: 0.6,
  },
  analyzeText: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.base,
  },
  preview: {
    flexDirection: "row",
    alignItems: "center",
    marginTop: sp.sm,
    padding: sp.sm,
    borderRadius: borderRadius.md,
    borderWidth: 1,
  },
  previewThumbnail: {
    width: 48,
    height: 36,
    borderRadius: borderRadius.sm,
  },
  previewMeta: {
    flex: 1,
    marginLeft: sp.sm,
    gap: 2,
  },
  platformBadge: {
    alignSelf: "flex-start",
    paddingHorizontal: 6,
    paddingVertical: 1,
    borderRadius: 4,
  },
  platformBadgeText: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: 10,
  },
  platformIconBox: {
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: "rgba(255,255,255,0.05)",
    borderRadius: borderRadius.sm,
  },
  previewId: {
    flex: 1,
    fontFamily: fontFamily.mono,
    fontSize: fontSize.xs,
  },
  error: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.sm,
    marginTop: sp.sm,
  },
  optionsLink: {
    flexDirection: "row",
    alignItems: "center",
    marginTop: sp.sm,
    alignSelf: "flex-start",
  },
  optionsText: {
    fontFamily: fontFamily.bodyMedium,
    fontSize: fontSize.sm,
    marginRight: sp.xs,
  },
});

export default URLInput;
