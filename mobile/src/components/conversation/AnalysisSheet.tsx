/**
 * AnalysisSheet — Bottom sheet qui affiche l'analyse d'une vidéo depuis
 * l'écran de conversation, sans le quitter.
 *
 * Affiche : header (titre vidéo + chaîne + thumbnail + plateforme + mots),
 * contenu markdown via AnalysisContentDisplay (disableScroll=true).
 *
 * États : loading (spinner), error (retry), empty (Quick Chat sans content).
 *
 * Le contenu n'est chargé et rendu qu'à la première ouverture : fermé
 * (index -1), le sheet rendait toute l'analyse hors écran à chaque montage
 * de la conversation.
 */

import React, { forwardRef, useCallback, useMemo, useState } from "react";
import {
  View,
  Text,
  StyleSheet,
  ActivityIndicator,
  Pressable,
} from "react-native";
import { Image } from "expo-image";
import BottomSheet, {
  BottomSheetScrollView,
  BottomSheetBackdrop,
  type BottomSheetProps,
  type BottomSheetBackdropProps,
} from "@gorhom/bottom-sheet";
import { useQuery } from "@tanstack/react-query";
import { Ionicons } from "@expo/vector-icons";

import { videoApi } from "@/services/api";
import { AnalysisContentDisplay } from "@/components/analysis/AnalysisContentDisplay";
import { useTheme } from "@/contexts/ThemeContext";
import { sp, borderRadius as br } from "@/theme/spacing";
import { fontFamily, fontSize } from "@/theme/typography";
import { palette } from "@/theme/colors";

interface AnalysisSheetProps {
  /** ID de l'analyse à afficher. Si null, le sheet n'effectue aucun fetch. */
  summaryId: string | null;
  /** Callback quand le sheet se ferme (swipe down ou backdrop tap). */
  onClose: () => void;
}

const SNAP_POINTS: BottomSheetProps["snapPoints"] = ["65%", "92%"];

export const AnalysisSheet = forwardRef<BottomSheet, AnalysisSheetProps>(
  ({ summaryId, onClose }, ref) => {
    const { colors } = useTheme();
    // Passe à true à la première ouverture et y reste (pas de re-rendu à
    // chaque ouverture/fermeture).
    const [hasOpened, setHasOpened] = useState(false);
    const handleChange = useCallback((index: number) => {
      if (index > -1) setHasOpened(true);
    }, []);

    const {
      data: summary,
      isLoading,
      error,
      refetch,
    } = useQuery({
      queryKey: ["video-summary", summaryId],
      queryFn: () => {
        if (!summaryId) throw new Error("no-summary-id");
        return videoApi.getSummary(summaryId);
      },
      enabled: !!summaryId && hasOpened,
      staleTime: 60_000,
    });

    const renderBackdrop = useCallback(
      (props: BottomSheetBackdropProps) => (
        <BottomSheetBackdrop
          {...props}
          appearsOnIndex={0}
          disappearsOnIndex={-1}
          opacity={0.5}
          pressBehavior="close"
        />
      ),
      [],
    );

    const platformLabel = useMemo(() => {
      if (!summary?.platform) return "YOUTUBE";
      return summary.platform.toUpperCase();
    }, [summary?.platform]);

    return (
      <BottomSheet
        ref={ref}
        index={-1}
        snapPoints={SNAP_POINTS}
        enablePanDownToClose
        onClose={onClose}
        onChange={handleChange}
        backdropComponent={renderBackdrop}
        backgroundStyle={[styles.bg, { backgroundColor: colors.bgPrimary }]}
        handleIndicatorStyle={{ backgroundColor: colors.textTertiary }}
      >
        <BottomSheetScrollView
          contentContainerStyle={styles.scrollContent}
          testID="analysis-sheet"
        >
          {summary ? (
            <View
              style={[styles.headerCard, { borderBottomColor: colors.border }]}
            >
              {summary.thumbnail ? (
                <Image
                  source={{ uri: summary.thumbnail }}
                  style={styles.thumb}
                  contentFit="cover"
                  accessibilityLabel="Miniature vidéo"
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
              <View style={styles.headerText}>
                <Text
                  style={[styles.title, { color: colors.textPrimary }]}
                  numberOfLines={2}
                >
                  {summary.title}
                </Text>
                {summary.channel ? (
                  <Text
                    style={[styles.channel, { color: colors.textSecondary }]}
                    numberOfLines={1}
                  >
                    {summary.channel}
                  </Text>
                ) : null}
                <View style={styles.metaRow}>
                  <View
                    style={[
                      styles.badge,
                      { backgroundColor: palette.indigo + "20" },
                    ]}
                  >
                    <Text style={[styles.badgeText, { color: palette.indigo }]}>
                      {platformLabel}
                    </Text>
                  </View>
                  {summary.wordCount ? (
                    <Text
                      style={[styles.metaText, { color: colors.textTertiary }]}
                    >
                      {summary.wordCount} mots
                    </Text>
                  ) : null}
                  {summary.mode ? (
                    <Text
                      style={[styles.metaText, { color: colors.textTertiary }]}
                    >
                      {summary.mode}
                    </Text>
                  ) : null}
                </View>
              </View>
            </View>
          ) : null}

          {isLoading ? (
            <View style={styles.center} testID="analysis-sheet-loading">
              <ActivityIndicator color={palette.indigo} />
              <Text
                style={[
                  styles.muted,
                  { color: colors.textTertiary, marginTop: sp.sm },
                ]}
              >
                Chargement du résumé…
              </Text>
            </View>
          ) : null}

          {error && !isLoading ? (
            <View style={styles.center} testID="analysis-sheet-error">
              <Ionicons
                name="alert-circle-outline"
                size={32}
                color={palette.amber}
              />
              <Text
                style={[
                  styles.muted,
                  {
                    color: colors.textTertiary,
                    marginTop: sp.sm,
                    textAlign: "center",
                  },
                ]}
              >
                Impossible de charger l'analyse
              </Text>
              <Pressable
                onPress={() => refetch()}
                accessibilityLabel="Réessayer"
                testID="analysis-sheet-retry"
                style={[
                  styles.retryButton,
                  {
                    borderColor: palette.indigo + "60",
                    backgroundColor: palette.indigo + "10",
                  },
                ]}
              >
                <Text style={[styles.retryText, { color: palette.indigo }]}>
                  Réessayer
                </Text>
              </Pressable>
            </View>
          ) : null}

          {!isLoading && !error && summary && !summary.content ? (
            <View style={styles.center} testID="analysis-sheet-empty">
              <Ionicons
                name="document-text-outline"
                size={32}
                color={colors.textTertiary}
              />
              <Text
                style={[
                  styles.muted,
                  {
                    color: colors.textTertiary,
                    marginTop: sp.sm,
                    textAlign: "center",
                  },
                ]}
              >
                Aucun résumé disponible. Lance l'analyse complète pour générer
                le contenu détaillé.
              </Text>
            </View>
          ) : null}

          {!isLoading && !error && summary?.content ? (
            <View
              style={styles.contentWrapper}
              testID="analysis-sheet-content"
            >
              <AnalysisContentDisplay
                content={summary.content}
                disableScroll
                bottomPadding={0}
              />
            </View>
          ) : null}
        </BottomSheetScrollView>
      </BottomSheet>
    );
  },
);

AnalysisSheet.displayName = "AnalysisSheet";

const styles = StyleSheet.create({
  bg: {
    borderTopLeftRadius: br.lg,
    borderTopRightRadius: br.lg,
  },
  scrollContent: {
    paddingBottom: 96,
  },
  headerCard: {
    flexDirection: "row",
    gap: sp.md,
    paddingHorizontal: sp.lg,
    paddingVertical: sp.md,
    borderBottomWidth: 1,
  },
  thumb: {
    width: 92,
    height: 56,
    borderRadius: br.sm,
    backgroundColor: "#222",
  },
  thumbFallback: {
    alignItems: "center",
    justifyContent: "center",
  },
  headerText: {
    flex: 1,
    gap: 4,
  },
  title: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.sm,
  },
  channel: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.xs,
  },
  metaRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: sp.sm,
    marginTop: 4,
    flexWrap: "wrap",
  },
  badge: {
    paddingHorizontal: 6,
    paddingVertical: 2,
    borderRadius: br.sm,
  },
  badgeText: {
    fontFamily: fontFamily.mono,
    fontSize: 9,
    letterSpacing: 1,
  },
  metaText: {
    fontFamily: fontFamily.body,
    fontSize: fontSize["2xs"],
  },
  center: {
    alignItems: "center",
    justifyContent: "center",
    paddingHorizontal: sp.lg,
    paddingVertical: sp.xl,
  },
  muted: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.xs,
  },
  retryButton: {
    marginTop: sp.md,
    paddingHorizontal: sp.lg,
    paddingVertical: sp.sm,
    borderRadius: br.full,
    borderWidth: 1,
  },
  retryText: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.xs,
  },
  contentWrapper: {
    paddingHorizontal: sp.md,
    paddingTop: sp.md,
  },
});

export default AnalysisSheet;
