/**
 * Accueil — coller un lien, c'est tout.
 *
 * Pas de recherche de vidéos ni de recommandations : on analyse une vidéo en
 * collant son lien ici, ou depuis le bouton « Partager » de l'app vidéo.
 * En dessous : crédits, astuce de partage, analyses récentes.
 */

import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  View,
  Text,
  ScrollView,
  RefreshControl,
  StyleSheet,
  Pressable,
} from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { router } from "expo-router";
import { useTabBarFootprint } from "@/hooks/useTabBarFootprint";
import type { SimpleBottomSheetRef } from "@/components/ui/SimpleBottomSheet";
import { useTheme } from "@/contexts/ThemeContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { useAuthStore } from "@/stores/authStore";
import { historyApi } from "@/services/api";
import { OfflineCache, CachePriority } from "@/services/OfflineCache";
import { useIsOffline } from "@/hooks/useNetworkStatus";
import { Avatar } from "@/components/ui/Avatar";
import { URLInput } from "@/components/home/URLInput";
import { CreditBar } from "@/components/home/CreditBar";
import { RecentCarousel } from "@/components/home/RecentCarousel";
import { OptionsSheet } from "@/components/home/OptionsSheet";
import { ShareTipCard } from "@/components/home/ShareTipCard";
import { ActiveAnalyses } from "@/components/home/ActiveAnalyses";
import { useAnalysisTasksStore } from "@/stores/analysisTasksStore";
import { DoodleBackground } from "@/components/ui/DoodleBackground";
import { supportedPlatformsText } from "@/constants/platforms";
import type { AnalysisSummary } from "@/types";
import { textStyles, fontFamily, fontSize } from "@/theme/typography";
import { sp } from "@/theme/spacing";

const RECENTS_CACHE_KEY = "home_recents";

export default function HomeScreen() {
  const insets = useSafeAreaInsets();
  const tabBarFootprint = useTabBarFootprint();
  const { colors } = useTheme();
  const { tr } = useLanguage();
  const user = useAuthStore((s) => s.user);
  const isOffline = useIsOffline();
  const optionsRef = useRef<SimpleBottomSheetRef>(null);

  const [recents, setRecents] = useState<AnalysisSummary[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);

  const loadData = useCallback(async () => {
    // Hors ligne : analyses récentes en cache (rien si le cache est vide)
    if (isOffline) {
      try {
        const cached =
          await OfflineCache.get<AnalysisSummary[]>(RECENTS_CACHE_KEY);
        if (cached) setRecents(cached);
      } finally {
        setIsLoading(false);
        setRefreshing(false);
      }
      return;
    }

    try {
      const history = await historyApi.getHistory(1, 10);
      setRecents(history.items);
      await OfflineCache.set(RECENTS_CACHE_KEY, history.items, {
        priority: CachePriority.HIGH,
        ttlMinutes: 7 * 24 * 60,
        tags: ["home"],
      });
    } catch {
      const cached =
        await OfflineCache.get<AnalysisSummary[]>(RECENTS_CACHE_KEY);
      if (cached) setRecents(cached);
    } finally {
      setIsLoading(false);
      setRefreshing(false);
    }
  }, [isOffline]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  // Une analyse suivie en arrière-plan vient de se terminer : elle rejoint
  // les récentes.
  const completedCount = useAnalysisTasksStore(
    (s) => s.tasks.filter((t) => t.status === "completed").length,
  );
  const lastCompletedCount = useRef(completedCount);
  useEffect(() => {
    if (completedCount > lastCompletedCount.current) loadData();
    lastCompletedCount.current = completedCount;
  }, [completedCount, loadData]);

  const handleRefresh = useCallback(() => {
    setRefreshing(true);
    loadData();
  }, [loadData]);

  const handleOptionsPress = useCallback(() => {
    optionsRef.current?.snapToIndex(0);
  }, []);

  const handleOptionsClose = useCallback(() => {
    optionsRef.current?.close();
  }, []);

  return (
    <View style={[styles.container, { backgroundColor: colors.bgPrimary }]}>
      <DoodleBackground variant="default" density="low" />
      <ScrollView
        style={styles.scroll}
        contentContainerStyle={[
          styles.scrollContent,
          {
            paddingTop: insets.top + sp.md,
            paddingBottom: tabBarFootprint,
          },
        ]}
        refreshControl={
          <RefreshControl
            refreshing={refreshing}
            onRefresh={handleRefresh}
            tintColor={colors.textTertiary}
          />
        }
        showsVerticalScrollIndicator={false}
        keyboardShouldPersistTaps="handled"
      >
        {/* Header */}
        <View style={styles.header}>
          <Text style={[textStyles.displaySm, { color: colors.textPrimary }]}>
            DeepSight
          </Text>
          <Pressable
            onPress={() => router.push("/(tabs)/profile")}
            hitSlop={8}
            accessibilityRole="button"
            accessibilityLabel={tr("Ouvrir le profil", "Open the profile")}
          >
            <Avatar uri={user?.avatar_url} name={user?.username} size="sm" />
          </Pressable>
        </View>

        <Text style={[styles.lead, { color: colors.textSecondary }]}>
          {tr(
            `Colle le lien d'une vidéo ${supportedPlatformsText(tr)} pour l'analyser.`,
            `Paste a ${supportedPlatformsText(tr)} video link to analyse it.`,
          )}
        </Text>

        <URLInput onOptionsPress={handleOptionsPress} />

        <CreditBar />

        <View style={styles.sectionSpacing}>
          <ActiveAnalyses />
        </View>

        <View style={styles.sectionSpacing}>
          <ShareTipCard />
        </View>

        <View style={styles.sectionSpacing}>
          <RecentCarousel
            title={tr("Récentes", "Recent")}
            items={recents}
            isLoading={isLoading}
            showEmpty
          />
        </View>
      </ScrollView>

      {/* Options Bottom Sheet */}
      <OptionsSheet ref={optionsRef} onClose={handleOptionsClose} />
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
  },
  scroll: {
    flex: 1,
  },
  scrollContent: {
    paddingHorizontal: sp.lg,
  },
  header: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    marginBottom: sp.md,
  },
  lead: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.base,
    marginBottom: sp.lg,
  },
  sectionSpacing: {
    marginTop: sp.lg,
  },
});
