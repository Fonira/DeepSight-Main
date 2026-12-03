/**
 * Florilège Tournesol — vidéos recommandées par la communauté Tournesol
 * (tournesol.app), affichées sur l'accueil. Un tap lance l'analyse DeepSight
 * de la vidéo, suivie en arrière-plan comme une analyse collée à la main.
 *
 * Données : proxy du backend (`tournesolApi`, requête authentifiée), tirage
 * aléatoire dans les 200 premières recommandations à chaque chargement.
 * Hors ligne : dernier florilège en cache.
 */

import React, { useCallback, useEffect, useState } from "react";
import {
  View,
  Text,
  StyleSheet,
  Pressable,
  ScrollView,
  ActivityIndicator,
  Alert,
  Linking,
} from "react-native";
import { Image } from "expo-image";
import { Ionicons } from "@expo/vector-icons";
import { useRouter } from "expo-router";
import { haptics } from "@/utils/haptics";
import { useTheme } from "@/contexts/ThemeContext";
import { tournesolApi, type TournesolRecommendation } from "@/services/api";
import { useLaunchAnalysis } from "@/hooks/useLaunchAnalysis";
import { useLaunchOptionsSheet } from "@/components/analysis/LaunchOptionsSheet";
import { OfflineCache, CachePriority } from "@/services/OfflineCache";
import { useIsOffline } from "@/hooks/useNetworkStatus";
import { sp, borderRadius } from "@/theme/spacing";
import { fontFamily, fontSize } from "@/theme/typography";
import { palette } from "@/theme/colors";

const TOURNESOL_LOGO = require("@/assets/platforms/tournesol-logo.png");

interface Props {
  language?: "fr" | "en";
  limit?: number;
  /** Changer cette valeur tire un nouveau florilège. */
  refreshTrigger?: number;
}

// Pool dans lequel on tire un florilège au hasard.
const POOL_SIZE = 200;

function shuffle<T>(items: T[]): T[] {
  return [...items].sort(() => Math.random() - 0.5);
}

function formatDuration(seconds?: number): string {
  if (!seconds) return "";
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return `${m}:${s.toString().padStart(2, "0")}`;
}

export function TournesolRecommendations({
  language = "fr",
  limit = 10,
  refreshTrigger = 0,
}: Props) {
  const { colors } = useTheme();
  const router = useRouter();
  const isOffline = useIsOffline();
  const launchAnalysis = useLaunchAnalysis();
  const { ask: askLaunchOptions, sheet: launchOptionsSheet } =
    useLaunchOptionsSheet();
  const [results, setResults] = useState<TournesolRecommendation[]>([]);
  const [loading, setLoading] = useState(true);
  const [launchingVideoId, setLaunchingVideoId] = useState<string | null>(null);
  const fr = language === "fr";

  const fetchRecommendations = useCallback(async () => {
    setLoading(true);
    const cacheKey = `tournesol_recos_${language}`;
    const fromCache = async () => {
      const cached =
        await OfflineCache.get<TournesolRecommendation[]>(cacheKey);
      setResults(
        cached && cached.length > 0 ? shuffle(cached).slice(0, limit) : [],
      );
    };

    try {
      if (isOffline) {
        await fromCache();
        return;
      }
      const offset = Math.floor(Math.random() * (POOL_SIZE - limit));
      const data = await tournesolApi.getRecommendations({
        limit,
        offset,
        language,
      });
      const fresh = (data.results ?? []).filter(
        (item) => item?.entity?.metadata?.video_id,
      );
      if (fresh.length === 0) {
        await fromCache();
        return;
      }
      setResults(shuffle(fresh));
      await OfflineCache.set(cacheKey, fresh, {
        priority: CachePriority.LOW,
        ttlMinutes: 3 * 24 * 60,
        tags: ["tournesol"],
      });
    } catch {
      await fromCache();
    } finally {
      setLoading(false);
    }
    // refreshTrigger : un nouveau tirage à chaque rafraîchissement de l'accueil.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [language, limit, refreshTrigger, isOffline]);

  useEffect(() => {
    fetchRecommendations();
  }, [fetchRecommendations]);

  const handleVideoPress = useCallback(
    async (item: TournesolRecommendation) => {
      if (launchingVideoId) return;
      const videoId = item.entity.metadata.video_id;
      void haptics.light();
      const video = {
        url: `https://www.youtube.com/watch?v=${videoId}`,
        platform: "youtube",
        title: item.entity.metadata.name,
        thumbnail: `https://img.youtube.com/vi/${videoId}/hqdefault.jpg`,
      };
      // Options de l'analyse d'abord (mode, langue, options supplémentaires).
      const options = await askLaunchOptions(video);
      if (!options) return;
      setLaunchingVideoId(videoId);
      try {
        const taskId = await launchAnalysis({ ...video, options });
        router.push({
          pathname: "/(tabs)/analysis/[id]",
          params: { id: taskId },
        });
      } catch (err: unknown) {
        Alert.alert(
          fr ? "Analyse impossible" : "Analysis unavailable",
          err instanceof Error && err.message
            ? err.message
            : fr
              ? "Réessaie dans un instant."
              : "Please try again in a moment.",
        );
      } finally {
        setLaunchingVideoId(null);
      }
    },
    [launchingVideoId, launchAnalysis, router, fr, askLaunchOptions],
  );

  const openTournesol = useCallback(() => {
    Linking.openURL("https://tournesol.app").catch(() => {});
  }, []);

  const scoreColor = (score: number) => {
    if (score >= 50) return "#22c55e";
    if (score >= 20) return "#eab308";
    return colors.textTertiary;
  };

  if (!loading && results.length === 0) {
    return null; // Rien à proposer (API muette et pas de cache)
  }

  return (
    <View
      style={[
        styles.container,
        {
          backgroundColor: palette.amber + "0F",
          borderColor: palette.amber + "40",
        },
      ]}
      testID="tournesol-florilege"
    >
      <Pressable
        style={styles.header}
        onPress={openTournesol}
        accessibilityRole="link"
        accessibilityLabel={
          fr
            ? "Florilège Tournesol — ouvrir tournesol.app"
            : "Tournesol picks — open tournesol.app"
        }
      >
        <Image
          source={TOURNESOL_LOGO}
          style={styles.tournesolIcon}
          contentFit="contain"
          accessible={false}
        />
        <View style={styles.headerText}>
          <Text style={[styles.sectionTitle, { color: colors.textPrimary }]}>
            {fr ? "Florilège Tournesol" : "Tournesol picks"}
          </Text>
          <Text style={[styles.subtitle, { color: colors.textTertiary }]}>
            {fr
              ? "Des vidéos de qualité choisies par la communauté Tournesol. Touche une vidéo pour l'analyser."
              : "Quality videos picked by the Tournesol community. Tap a video to analyse it."}
          </Text>
        </View>
        <Ionicons name="open-outline" size={16} color={colors.textTertiary} />
      </Pressable>

      {loading ? (
        <View style={styles.loadingContainer}>
          <ActivityIndicator size="small" color={palette.amber} />
        </View>
      ) : (
        <ScrollView
          horizontal
          showsHorizontalScrollIndicator={false}
          contentContainerStyle={styles.list}
          decelerationRate="fast"
          snapToInterval={CARD_WIDTH + sp.md}
        >
          {results.map((item) => {
            const videoId = item.entity.metadata.video_id;
            const score = item.collective_rating?.tournesol_score ?? 0;
            const color = scoreColor(score);
            const launching = launchingVideoId === videoId;
            return (
              <Pressable
                key={item.entity.uid || videoId}
                style={[
                  styles.card,
                  {
                    backgroundColor: colors.bgElevated,
                    borderColor: colors.border,
                  },
                ]}
                onPress={() => handleVideoPress(item)}
                disabled={launchingVideoId !== null}
                accessibilityRole="button"
                accessibilityLabel={`${fr ? "Analyser" : "Analyse"}: ${item.entity.metadata.name}`}
              >
                <View>
                  <Image
                    source={{
                      uri: `https://img.youtube.com/vi/${videoId}/mqdefault.jpg`,
                    }}
                    style={styles.thumbnail}
                    contentFit="cover"
                    recyclingKey={videoId}
                    accessible={false}
                  />
                  <View
                    style={[
                      styles.scoreBadge,
                      {
                        backgroundColor: "rgba(0,0,0,0.65)",
                        borderColor: color + "80",
                      },
                    ]}
                  >
                    <Image
                      source={TOURNESOL_LOGO}
                      style={styles.scoreIcon}
                      contentFit="contain"
                      accessible={false}
                    />
                    <Text style={[styles.scoreText, { color }]}>
                      {score > 0 ? "+" : ""}
                      {Math.round(score)}
                    </Text>
                  </View>
                  {item.entity.metadata.duration ? (
                    <View style={styles.durationBadge}>
                      <Text style={styles.durationText}>
                        {formatDuration(item.entity.metadata.duration)}
                      </Text>
                    </View>
                  ) : null}
                </View>

                <View style={styles.cardInfo}>
                  <Text
                    style={[styles.cardTitle, { color: colors.textPrimary }]}
                    numberOfLines={2}
                  >
                    {item.entity.metadata.name}
                  </Text>
                  <Text
                    style={[styles.cardChannel, { color: colors.textTertiary }]}
                    numberOfLines={1}
                  >
                    {item.entity.metadata.uploader || "YouTube"}
                  </Text>
                </View>

                <View
                  style={[
                    styles.analyzeCta,
                    { backgroundColor: palette.indigo + "18" },
                  ]}
                >
                  {launching ? (
                    <ActivityIndicator size="small" color={palette.indigo} />
                  ) : (
                    <Ionicons
                      name="sparkles"
                      size={12}
                      color={palette.indigo}
                    />
                  )}
                  <Text style={[styles.analyzeText, { color: palette.indigo }]}>
                    {fr ? "Analyser" : "Analyse"}
                  </Text>
                </View>
              </Pressable>
            );
          })}
        </ScrollView>
      )}
      {launchOptionsSheet}
    </View>
  );
}

const CARD_WIDTH = 200;

const styles = StyleSheet.create({
  container: {
    marginTop: sp.xl,
    paddingVertical: sp.md,
    borderRadius: borderRadius.lg,
    borderWidth: 1,
  },
  header: {
    flexDirection: "row",
    alignItems: "center",
    gap: sp.sm,
    paddingHorizontal: sp.md,
    marginBottom: sp.md,
  },
  headerText: {
    flex: 1,
    gap: 2,
  },
  tournesolIcon: {
    width: 30,
    height: 30,
  },
  sectionTitle: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.lg,
  },
  subtitle: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.xs,
  },
  loadingContainer: {
    height: 200,
    alignItems: "center",
    justifyContent: "center",
  },
  list: {
    paddingHorizontal: sp.md,
    gap: sp.md,
  },
  card: {
    width: CARD_WIDTH,
    borderRadius: borderRadius.lg,
    borderWidth: 1,
    overflow: "hidden",
  },
  thumbnail: {
    width: CARD_WIDTH,
    height: 112,
  },
  scoreBadge: {
    position: "absolute",
    top: 6,
    left: 6,
    flexDirection: "row",
    alignItems: "center",
    gap: 3,
    paddingHorizontal: 6,
    paddingVertical: 2,
    borderRadius: 6,
    borderWidth: 1,
  },
  scoreIcon: {
    width: 12,
    height: 12,
  },
  scoreText: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: 11,
  },
  durationBadge: {
    position: "absolute",
    bottom: 4,
    right: 4,
    backgroundColor: "rgba(0,0,0,0.75)",
    paddingHorizontal: 5,
    paddingVertical: 1,
    borderRadius: 4,
  },
  durationText: {
    fontFamily: fontFamily.bodyMedium,
    fontSize: 10,
    color: "#fff",
  },
  cardInfo: {
    padding: sp.sm,
    gap: 2,
    minHeight: 58,
  },
  cardTitle: {
    fontFamily: fontFamily.bodyMedium,
    fontSize: fontSize.xs,
    lineHeight: fontSize.xs * 1.3,
  },
  cardChannel: {
    fontFamily: fontFamily.body,
    fontSize: 10,
  },
  analyzeCta: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    gap: 4,
    paddingVertical: 6,
    marginHorizontal: sp.sm,
    marginBottom: sp.sm,
    borderRadius: borderRadius.md,
  },
  analyzeText: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: 11,
  },
});

export default TournesolRecommendations;
