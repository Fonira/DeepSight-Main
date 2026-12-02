/**
 * Feuille « Options de l'analyse », affichée avant chaque lancement depuis
 * l'accueil (lien collé, florilège Tournesol).
 *
 *   const { ask, sheet } = useLaunchOptionsSheet();
 *   const options = await ask({ url, platform, title, thumbnail });
 *   if (options) await launchAnalysis({ url, ..., options });
 *   …
 *   return <>{…}{sheet}</>;
 */

import React, { useCallback, useRef, useState } from "react";
import {
  Modal,
  View,
  Text,
  Pressable,
  ScrollView,
  StyleSheet,
} from "react-native";
import { Image } from "expo-image";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { useTheme } from "@/contexts/ThemeContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { useAnalysisStore } from "@/stores/analysisStore";
import { platformDisplay } from "@/constants/platforms";
import { launchDefaults, type LaunchOptions } from "@/utils/launchOptions";
import { LaunchOptionsForm } from "./LaunchOptionsForm";
import { sp, borderRadius } from "@/theme/spacing";
import { fontFamily, fontSize } from "@/theme/typography";

export interface LaunchVideo {
  url: string;
  platform?: string;
  title?: string;
  thumbnail?: string;
}

interface LaunchOptionsSheetProps {
  video: LaunchVideo | null;
  onConfirm: (options: LaunchOptions) => void;
  onCancel: () => void;
}

export const LaunchOptionsSheet: React.FC<LaunchOptionsSheetProps> = ({
  video,
  onConfirm,
  onCancel,
}) => {
  const { colors } = useTheme();
  const { tr } = useLanguage();
  const insets = useSafeAreaInsets();
  const visible = video !== null;
  const display = platformDisplay(video?.platform);

  return (
    <Modal
      visible={visible}
      transparent
      animationType="slide"
      onRequestClose={onCancel}
      statusBarTranslucent
    >
      <View style={styles.backdrop}>
        <Pressable
          style={StyleSheet.absoluteFill}
          onPress={onCancel}
          accessibilityRole="button"
          accessibilityLabel={tr("Fermer", "Close")}
        />
        <View
          style={[
            styles.sheet,
            {
              backgroundColor: colors.bgPrimary,
              borderColor: colors.border,
              paddingBottom: insets.bottom + sp.md,
            },
          ]}
          testID="launch-options-sheet"
        >
          <View style={[styles.handle, { backgroundColor: colors.border }]} />
          <Text style={[styles.title, { color: colors.textPrimary }]}>
            {tr("Options de l'analyse", "Analysis options")}
          </Text>
          {video ? (
            <View style={styles.videoRow}>
              {video.thumbnail ? (
                <Image
                  source={{ uri: video.thumbnail }}
                  style={styles.thumb}
                  contentFit="cover"
                  accessible={false}
                />
              ) : null}
              <View style={styles.videoText}>
                <Text
                  style={[styles.videoTitle, { color: colors.textSecondary }]}
                  numberOfLines={2}
                >
                  {video.title || video.url}
                </Text>
                <Text
                  style={[styles.videoPlatform, { color: colors.textTertiary }]}
                >
                  {display.label}
                </Text>
              </View>
            </View>
          ) : null}
          <ScrollView
            style={styles.scroll}
            contentContainerStyle={styles.scrollContent}
            showsVerticalScrollIndicator={false}
          >
            {video ? (
              <LaunchOptionsForm
                initial={launchDefaults(useAnalysisStore.getState().options)}
                onConfirm={onConfirm}
                onCancel={onCancel}
              />
            ) : null}
          </ScrollView>
        </View>
      </View>
    </Modal>
  );
};

/** Ouvre la feuille et attend le choix : les options, ou null (annulé). */
export function useLaunchOptionsSheet() {
  const [video, setVideo] = useState<LaunchVideo | null>(null);
  const resolveRef = useRef<((options: LaunchOptions | null) => void) | null>(
    null,
  );

  const finish = useCallback((options: LaunchOptions | null) => {
    const resolve = resolveRef.current;
    resolveRef.current = null;
    setVideo(null);
    resolve?.(options);
  }, []);

  const ask = useCallback(
    (next: LaunchVideo) =>
      new Promise<LaunchOptions | null>((resolve) => {
        resolveRef.current?.(null);
        resolveRef.current = resolve;
        setVideo(next);
      }),
    [],
  );

  const sheet = (
    <LaunchOptionsSheet
      video={video}
      onConfirm={(options) => finish(options)}
      onCancel={() => finish(null)}
    />
  );

  return { ask, sheet };
}

const styles = StyleSheet.create({
  backdrop: {
    flex: 1,
    justifyContent: "flex-end",
    backgroundColor: "rgba(0,0,0,0.55)",
  },
  sheet: {
    maxHeight: "92%",
    borderTopLeftRadius: borderRadius.xl,
    borderTopRightRadius: borderRadius.xl,
    borderWidth: StyleSheet.hairlineWidth,
    paddingHorizontal: sp.lg,
    paddingTop: sp.sm,
  },
  handle: {
    alignSelf: "center",
    width: 40,
    height: 4,
    borderRadius: 2,
    marginBottom: sp.md,
  },
  title: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.lg,
  },
  videoRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: sp.md,
    marginTop: sp.sm,
  },
  thumb: {
    width: 64,
    height: 36,
    borderRadius: borderRadius.sm,
  },
  videoText: {
    flex: 1,
    gap: 2,
  },
  videoTitle: {
    fontFamily: fontFamily.bodyMedium,
    fontSize: fontSize.xs,
  },
  videoPlatform: {
    fontFamily: fontFamily.body,
    fontSize: fontSize["2xs"],
  },
  scroll: {
    flexGrow: 0,
  },
  scrollContent: {
    paddingTop: sp.xs,
    paddingBottom: sp.sm,
  },
});

export default LaunchOptionsSheet;
