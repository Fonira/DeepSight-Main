import React, { useCallback, useMemo, useRef, useState } from "react";
import {
  View,
  Text,
  Pressable,
  StatusBar,
  StyleSheet,
  Alert,
} from "react-native";
import { useLocalSearchParams, useRouter, useFocusEffect } from "expo-router";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { useTabBarFootprint } from "@/hooks/useTabBarFootprint";
import { useQuery } from "@tanstack/react-query";
import Animated, {
  useSharedValue,
  useAnimatedStyle,
  useAnimatedScrollHandler,
  withSpring,
  withTiming,
} from "react-native-reanimated";
import { Ionicons } from "@expo/vector-icons";
import { AppHeader, HeaderIconButton } from "@/components/navigation/AppHeader";
import { useTheme } from "@/contexts/ThemeContext";
import { sp, borderRadius } from "@/theme/spacing";
import { fontFamily, fontSize } from "@/theme/typography";
import { palette } from "@/theme/colors";
import { springs } from "@/theme/animations";
import { videoApi } from "@/services/api";
import { OfflineCache, CachePriority } from "@/services/OfflineCache";
import { useIsOffline } from "@/hooks/useNetworkStatus";
import { useAnalysisTasksStore, selectTask } from "@/stores/analysisTasksStore";
import { useLaunchAnalysis } from "@/hooks/useLaunchAnalysis";
import { useTabBarStore } from "@/stores/tabBarStore";
import type { AnalysisSummary } from "@/types";
import { AnalysisSkeleton } from "@/components/ui/SkeletonLoader";
import { VideoPlayer } from "@/components/analysis/VideoPlayer";
import { ExternalVideoLink } from "@/components/analysis/ExternalVideoLink";
import { StreamingOverlay } from "@/components/analysis/StreamingOverlay";
import { AnalysisContentDisplay } from "@/components/analysis/AnalysisContentDisplay";
import { ActionBar } from "@/components/analysis/ActionBar";
import { AskBar, ASK_BAR_HEIGHT } from "@/components/analysis/AskBar";
import { DoodleBackground } from "@/components/ui/DoodleBackground";
import { ExportMenu } from "@/components/export";
import { AcademicSourcesSection } from "@/components/academic";
import { FactCheckButton } from "@/components/factcheck";
import { WebEnrichment } from "@/components/enrichment";
import { VisualTab } from "@/components/analysis/VisualTab";
import type { VisualAnalysis, CommunityTake, ExternalPagesData } from "@/types";
import { usePlan } from "@/contexts/PlanContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { CommunityTakeSection } from "@/components/CommunityTakeSection";
import { ExternalSourcesSection } from "@/components/ExternalSourcesSection";
import {
  SemanticHighlighterProvider,
  HighlightNavigationBar,
  PassageActionSheet,
  useSemanticHighlighter,
} from "@/components/highlight";
import { SearchBar as IntraSearchBar } from "@/components/search/SearchBar";
import type { WithinMatchItem } from "@/services/api";

// Le chat vit dans la route /conversation (barre « Pose une question »).
const TAB_LABELS = ["Résumé", "Sources", "Visuel"] as const;
const TAB_COUNT = TAB_LABELS.length;

// Sub-composant : contrôle l'ouverture du PassageActionSheet quand
// `activePassageId` change. Doit être rendu DANS le SemanticHighlighterProvider.
const HighlightActionSheetController: React.FC<{
  summaryId: number;
}> = ({ summaryId }) => {
  const ctx = useSemanticHighlighter();
  const [m, setM] = useState<WithinMatchItem | null>(null);

  React.useEffect(() => {
    if (!ctx?.activePassageId) {
      setM(null);
      return;
    }
    const found = ctx.matches.find((x) => x.passage_id === ctx.activePassageId);
    setM(found ?? null);
  }, [ctx?.activePassageId, ctx?.matches]);

  return (
    <PassageActionSheet
      match={m}
      query={ctx?.query ?? ""}
      summaryId={summaryId}
      isOpen={!!m}
      onClose={() => {
        ctx?.setActivePassageId(null);
        setM(null);
      }}
    />
  );
};

// Sub-composant : input de la SearchBar intra-analyse, branchée au Provider.
// Debounce 300ms avant de pousser dans `ctx.setQuery`.
const IntraAnalysisSearchInput: React.FC = () => {
  const ctx = useSemanticHighlighter();
  const [localValue, setLocalValue] = useState(ctx?.query ?? "");

  React.useEffect(() => {
    const t = setTimeout(() => ctx?.setQuery(localValue), 300);
    return () => clearTimeout(t);
  }, [localValue, ctx]);

  return (
    <View style={{ paddingHorizontal: sp.lg, paddingVertical: sp.sm }}>
      <IntraSearchBar
        value={localValue}
        onChangeText={setLocalValue}
        autoFocus
        placeholder="Rechercher dans cette analyse…"
      />
    </View>
  );
};

function AnalysisDetailScreenInner() {
  // Note : `q` / `highlight` pilotent l'état initial de la SearchBar intra-analyse
  // (`searchBarVisible = Boolean(q)`) et l'`initialPassageId` du provider semantic.
  const { id, backTo, initialTab, q, highlight } = useLocalSearchParams<{
    id: string;
    backTo?: string;
    initialTab?: string;
    q?: string;
    highlight?: string;
  }>();
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const tabBarFootprint = useTabBarFootprint();
  const { colors, isDark } = useTheme();
  // `id` est soit un task_id (analyse lancée depuis l'app, suivie par
  // AnalysisTaskRunner), soit un summary_id (bibliothèque, notification…).
  const task = useAnalysisTasksStore(
    useCallback((state) => selectTask(state, id), [id]),
  );
  const setViewing = useAnalysisTasksStore((s) => s.setViewing);
  const markSeen = useAnalysisTasksStore((s) => s.markSeen);
  const removeTask = useAnalysisTasksStore((s) => s.removeTask);
  const launchAnalysis = useLaunchAnalysis();
  const isOffline = useIsOffline();

  const initialTabIndex = Math.min(
    Math.max(Number(initialTab ?? "0") || 0, 0),
    TAB_COUNT - 1,
  );

  const [activeTab, setActiveTab] = useState(initialTabIndex);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [isExportVisible, setIsExportVisible] = useState(false);
  const [searchBarVisible, setSearchBarVisible] = useState(Boolean(q));
  const [tabBarWidth, setTabBarWidth] = useState(0);
  const scrollY = useSharedValue(0);
  // Mode lecture (voir handleContentScroll) : barres du bas repliées ou non.
  const barsHidden = useSharedValue(0);
  const barsTarget = useSharedValue(0);
  const barsHeight = useSharedValue(0);
  const lastScrollY = useSharedValue(0);
  const tabIndicatorX = useSharedValue(initialTabIndex);
  const { plan } = usePlan();
  const { language } = useLanguage();

  // Overlay de progression : visible pendant l'analyse, puis le temps de
  // l'animation de fin. Une analyse déjà terminée à l'ouverture s'affiche
  // directement.
  const [overlayDone, setOverlayDone] = useState(
    () => task?.status === "completed",
  );
  const prevIdRef = useRef(id);
  React.useEffect(() => {
    if (id !== prevIdRef.current) {
      prevIdRef.current = id;
      setOverlayDone(
        selectTask(useAnalysisTasksStore.getState(), id)?.status ===
          "completed",
      );
      setIsFullscreen(false);
      scrollY.value = 0;
      lastScrollY.value = 0;
      barsTarget.value = 0;
      barsHidden.value = 0;
    }
  }, [id, scrollY, lastScrollY, barsTarget, barsHidden]);

  const isProcessing = task?.status === "running";
  const effectiveId = task
    ? task.status === "completed"
      ? (task.summaryId ?? null)
      : null
    : (id ?? null);
  const showStreamingOverlay =
    !!task &&
    (task.status === "running" ||
      task.status === "failed" ||
      (task.status === "completed" && !overlayDone));
  // Terminée sans summary_id retrouvé (rare) : l'analyse est dans la bibliothèque.
  const summaryNotFound = task?.status === "completed" && !task.summaryId;
  const canFetchSummary = !!effectiveId;

  // Pas de toast « Analyse prête » pour l'analyse affichée ; ouverte = vue.
  useFocusEffect(
    useCallback(() => {
      if (!id) return undefined;
      setViewing(id);
      return () => setViewing(null);
    }, [id, setViewing]),
  );
  React.useEffect(() => {
    if (task?.status === "completed" && id) markSeen(id);
  }, [task?.status, id, markSeen]);

  const {
    data: summary,
    isLoading,
    error,
    refetch,
  } = useQuery({
    queryKey: ["summary", effectiveId],
    queryFn: async () => {
      const cacheKey = `summary_${effectiveId}`;

      // Offline: serve from cache or throw
      if (isOffline) {
        const cached = await OfflineCache.get<AnalysisSummary>(cacheKey);
        if (cached) return cached;
        throw new Error("OFFLINE_NO_CACHE");
      }

      // Online: fetch and cache on success, fallback to cache on network failure
      try {
        const result = await videoApi.getSummary(effectiveId!);
        // Persist for offline access (HIGH priority, 7-day TTL)
        await OfflineCache.set(cacheKey, result, {
          priority: CachePriority.HIGH,
          ttlMinutes: 7 * 24 * 60,
          tags: ["summaries"],
        });
        return result;
      } catch (err) {
        const cached = await OfflineCache.get<AnalysisSummary>(cacheKey);
        if (cached) return cached;
        throw err;
      }
    },
    enabled: canFetchSummary,
    // Keep retry count below the circuit breaker threshold (5 failures = open).
    // 2 retries = 3 total attempts → safely under the threshold.
    // Skip retries when offline — cache miss won't become a hit by retrying.
    retry: isOffline ? 0 : 2,
    retryDelay: (attempt) => Math.min(1000 * 2 ** attempt, 8000),
  });

  const [isFavorite, setIsFavorite] = useState(summary?.isFavorite ?? false);

  React.useEffect(() => {
    if (summary) setIsFavorite(summary.isFavorite);
  }, [summary]);

  const handleBack = useCallback(() => {
    if (backTo === "library") {
      router.replace("/(tabs)/library");
    } else if (backTo === "tutor") {
      router.replace("/(tabs)/tutor");
    } else if (backTo === "home") {
      router.replace("/(tabs)");
    } else {
      router.back();
    }
  }, [router, backTo]);

  /** Lance une nouvelle analyse depuis l'accueil */
  const handleNewAnalysis = useCallback(() => {
    router.replace("/(tabs)");
  }, [router]);

  const handleTabPress = useCallback(
    (index: number) => {
      setActiveTab(index);
      tabIndicatorX.value = withSpring(index, springs.slide);
      // Seul le résumé pilote le mode lecture : chaque page repart en haut.
      scrollY.value = 0;
      lastScrollY.value = 0;
      barsTarget.value = 0;
      barsHidden.value = 0;
    },
    [tabIndicatorX, scrollY, lastScrollY, barsTarget, barsHidden],
  );

  /** Quitter l'écran : l'analyse continue (suivi global + push à la fin). */
  const handleBackground = useCallback(() => {
    if (router.canGoBack()) router.back();
    else router.replace("/(tabs)");
  }, [router]);

  const handleCancelAnalysis = useCallback(async () => {
    // Notify backend to stop processing
    if (id) {
      try {
        await videoApi.cancelTask(id);
      } catch (err) {
        if (__DEV__) console.warn("[CANCEL] Error cancelling task:", err);
      }
      removeTask(id);
    }
    handleBackground();
  }, [removeTask, handleBackground, id]);

  /** Relance l'analyse après un échec (nouvelle tâche, même vidéo). */
  const handleRetryAnalysis = useCallback(async () => {
    if (!task) return;
    try {
      const newTaskId = await launchAnalysis({
        url: task.url,
        platform: task.platform,
        thumbnail: task.thumbnail,
      });
      removeTask(task.taskId);
      router.replace({
        pathname: "/(tabs)/analysis/[id]",
        params: { id: newTaskId },
      });
    } catch (err) {
      Alert.alert(
        "L'analyse n'a pas démarré",
        err instanceof Error ? err.message : "Réessaie dans un instant.",
      );
    }
  }, [task, launchAnalysis, removeTask, router]);

  const handleOverlayComplete = useCallback(() => {
    setOverlayDone(true);
  }, []);

  const handleToggleFullscreen = useCallback(() => {
    setIsFullscreen((prev) => !prev);
  }, []);

  // Cacher la TabBar globale en mode fullscreen — `useFocusEffect` garantit
  // que la TabBar est réaffichée dès que l'écran perd le focus (back nav,
  // tab switch, modal stack), pas seulement au démontage. Évite que la
  // TabBar reste invisible si l'écran crash entre hide(true) et hide(false).
  const setTabBarHidden = useTabBarStore((s) => s.setTabBarHidden);
  useFocusEffect(
    React.useCallback(() => {
      setTabBarHidden(isFullscreen);
      return () => setTabBarHidden(false);
    }, [isFullscreen, setTabBarHidden]),
  );

  // ── Mode lecture ──────────────────────────────────────────────────────
  // En descendant dans le texte, la vignette vidéo (VideoPlayer, via scrollY)
  // et les barres du bas se replient pour agrandir la zone de lecture ; elles
  // reviennent dès qu'on remonte ou qu'on revient en haut. Tout se passe sur
  // le thread UI : le défilement ne dépend pas du thread JS.
  const handleContentScroll = useAnimatedScrollHandler({
    onScroll: (event) => {
      const y = event.contentOffset.y;
      const dy = y - lastScrollY.value;
      lastScrollY.value = y;
      scrollY.value = y;
      let target = barsTarget.value;
      if (y < 80) target = 0;
      else if (dy > 6) target = 1;
      else if (dy < -6) target = 0;
      if (target !== barsTarget.value) {
        barsTarget.value = target;
        barsHidden.value = withTiming(target, { duration: 180 });
      }
    },
  });
  const bottomBarsStyle = useAnimatedStyle(() => {
    if (barsHeight.value === 0) return {};
    return {
      height: barsHeight.value * (1 - barsHidden.value),
      opacity: 1 - barsHidden.value,
    };
  });
  const tabWidth = tabBarWidth > 0 ? tabBarWidth / TAB_COUNT : 0;
  const tabIndicatorStyle = useAnimatedStyle(() => ({
    width: tabWidth,
    transform: [{ translateX: tabIndicatorX.value * tabWidth }],
  }));

  // ── Éléments réutilisables ────────────────────────────────────────────────

  /** Tab bar identique en mode normal et fullscreen */
  const TabBar = (
    <View
      style={[styles.tabBar, { borderBottomColor: colors.border }]}
      onLayout={(e) => setTabBarWidth(e.nativeEvent.layout.width)}
    >
      {TAB_LABELS.map((label, index) => (
        <Pressable
          key={label}
          onPress={() => handleTabPress(index)}
          style={styles.tabButton}
          accessibilityLabel={label}
          accessibilityRole="tab"
          accessibilityState={{ selected: activeTab === index }}
        >
          <Text
            style={[
              styles.tabLabel,
              {
                color:
                  activeTab === index ? palette.indigo : colors.textTertiary,
              },
              activeTab === index && styles.tabLabelActive,
            ]}
          >
            {label}
          </Text>
        </Pressable>
      ))}
      <Animated.View
        style={[
          styles.tabIndicator,
          { backgroundColor: palette.indigo },
          tabIndicatorStyle,
        ]}
      />
      <Pressable
        onPress={handleToggleFullscreen}
        style={styles.expandButton}
        accessibilityLabel={
          isFullscreen ? "Quitter le plein écran" : "Plein écran"
        }
        accessibilityRole="button"
      >
        <Ionicons
          name={isFullscreen ? "contract-outline" : "expand-outline"}
          size={18}
          color={colors.textTertiary}
        />
      </Pressable>
    </View>
  );

  const effectiveSummaryIdStr = effectiveId ?? "";
  const canExport = !!summary && !isProcessing;
  const sourcesEnabled = !!summary && !!effectiveSummaryIdStr;

  /**
   * Pages : seule la page active est montée. Le PagerView montait les
   * 4 pages d'un coup et volait les glissements verticaux (Android).
   * Rendu au même endroit en mode normal et plein écran : basculer en plein
   * écran ne remonte plus toute l'analyse.
   */
  // Props stables pour le document mémorisé (AnalysisContentDisplay) : un
  // `footer` ou un `onRetry` recréés à chaque rendu le redessinaient en entier.
  const handleRetryFetch = useCallback(() => {
    refetch();
  }, [refetch]);
  const openSubscription = useCallback(() => {
    router.push("/(tabs)/subscription");
  }, [router]);
  const communityTake =
    (summary as { community_analysis?: CommunityTake | null } | undefined)
      ?.community_analysis ?? null;
  const externalPages =
    (summary as { external_pages?: ExternalPagesData | null } | undefined)
      ?.external_pages ?? null;
  const contentLanguage = (language as "fr" | "en") || "fr";
  // 💬 Verdict communauté + 🔗 Sources externes citées, dans le scroll du résumé.
  // Spec : docs/superpowers/specs/2026-05-17-comments-community-take.md §7.2
  //        docs/superpowers/specs/2026-05-17-pages-externes-citees.md §9
  const summaryFooter = useMemo(
    () => (
      <>
        <CommunityTakeSection
          take={communityTake}
          language={contentLanguage}
          onUpgradeClick={openSubscription}
        />
        <ExternalSourcesSection
          data={externalPages}
          language={contentLanguage}
          onUpgradeClick={openSubscription}
        />
      </>
    ),
    [communityTake, externalPages, contentLanguage, openSubscription],
  );

  const Pages = (
    <View style={styles.pages}>
      {activeTab === 0 ? (
        <View style={styles.page}>
          <AnalysisContentDisplay
            content={summary?.content}
            isLoading={isLoading && canFetchSummary}
            error={error && !isProcessing ? "Erreur de chargement" : null}
            onRetry={handleRetryFetch}
            // Le container parent réserve déjà la footprint TabBar — le scroll
            // du content peut donc se contenter d'une marge respiration.
            bottomPadding={isFullscreen ? insets.bottom + sp.lg : sp["2xl"]}
            footer={summaryFooter}
            onScroll={handleContentScroll}
          />
        </View>
      ) : activeTab === 1 ? (
        <View style={styles.page}>
          {sourcesEnabled ? (
            <Animated.ScrollView
              contentContainerStyle={styles.sourcesScrollContent}
              showsVerticalScrollIndicator={false}
            >
              <View style={styles.sourcesHeader}>
                <FactCheckButton
                  summaryId={effectiveSummaryIdStr}
                  disabled={isOffline}
                />
              </View>
              <WebEnrichment
                summaryId={effectiveSummaryIdStr}
                disabled={isOffline}
              />
              <AcademicSourcesSection
                summaryId={effectiveSummaryIdStr}
                userPlan={plan}
                onUpgrade={openSubscription}
              />
            </Animated.ScrollView>
          ) : (
            <View style={styles.sourcesEmpty}>
              <Ionicons
                name="library-outline"
                size={48}
                color={colors.textTertiary}
              />
              <Text
                style={[
                  styles.sourcesEmptyText,
                  { color: colors.textSecondary },
                ]}
              >
                Sources disponibles après l'analyse
              </Text>
            </View>
          )}
        </View>
      ) : (
        <View style={styles.page}>
          <VisualTab
            visualAnalysis={
              (
                summary as
                  | { visual_analysis?: VisualAnalysis | null }
                  | undefined
              )?.visual_analysis ?? null
            }
            bottomPadding={isFullscreen ? insets.bottom + sp.lg : sp["2xl"]}
          />
        </View>
      )}
    </View>
  );

  const BackHeader = <AppHeader showBack onBack={handleBack} title="Analyse" />;

  // Loading state
  if (isLoading && !isProcessing) {
    return (
      <View style={[styles.container, { backgroundColor: colors.bgPrimary }]}>
        <StatusBar barStyle={isDark ? "light-content" : "dark-content"} />
        {BackHeader}
        <AnalysisSkeleton />
      </View>
    );
  }

  // Summary not found after polling history
  if (summaryNotFound) {
    return (
      <View style={[styles.container, { backgroundColor: colors.bgPrimary }]}>
        <StatusBar barStyle={isDark ? "light-content" : "dark-content"} />
        {BackHeader}
        <View style={styles.errorContainer}>
          <Ionicons
            name="search-outline"
            size={48}
            color={colors.textTertiary}
          />
          <Text style={[styles.errorText, { color: colors.textSecondary }]}>
            Analyse introuvable
          </Text>
          <Pressable
            onPress={handleBack}
            style={[
              styles.actionButton,
              { backgroundColor: colors.accentPrimary },
            ]}
            accessibilityLabel="Retour"
            accessibilityRole="button"
          >
            <Text style={styles.actionButtonText}>Retour</Text>
          </Pressable>
        </View>
      </View>
    );
  }

  // Error state
  if (error && !task && !summary) {
    const isOfflineNoCache =
      isOffline || (error as Error)?.message === "OFFLINE_NO_CACHE";
    return (
      <View style={[styles.container, { backgroundColor: colors.bgPrimary }]}>
        <StatusBar barStyle={isDark ? "light-content" : "dark-content"} />
        {BackHeader}
        <View style={styles.errorContainer}>
          <Ionicons
            name={
              isOfflineNoCache
                ? "cloud-offline-outline"
                : "alert-circle-outline"
            }
            size={48}
            color={isOfflineNoCache ? colors.textSecondary : colors.accentError}
          />
          <Text style={[styles.errorText, { color: colors.textSecondary }]}>
            {isOfflineNoCache
              ? "Hors ligne — cette analyse n'est pas encore en cache. Reconnectez-vous pour la télécharger."
              : "Impossible de charger l'analyse"}
          </Text>
          <Pressable
            onPress={() => refetch()}
            style={[
              styles.actionButton,
              { backgroundColor: colors.accentPrimary },
            ]}
            accessibilityLabel="Réessayer"
            accessibilityRole="button"
          >
            <Text style={styles.actionButtonText}>Réessayer</Text>
          </Pressable>
          <Pressable
            onPress={handleNewAnalysis}
            style={[
              styles.actionButton,
              { backgroundColor: colors.bgElevated, marginTop: sp.xs },
            ]}
            accessibilityLabel="Nouvelle analyse"
            accessibilityRole="button"
          >
            <Ionicons
              name="add-outline"
              size={16}
              color={colors.textSecondary}
              style={{ marginRight: sp.xs }}
            />
            <Text
              style={[styles.actionButtonText, { color: colors.textSecondary }]}
            >
              Nouvelle analyse
            </Text>
          </Pressable>
        </View>
      </View>
    );
  }

  // SemanticHighlighter — summaryId effectif (peut être 0 tant qu'un task_id
  // n'est pas résolu). Le `key` force un re-mount quand l'id devient valide,
  // ce qui réinitialise correctement le state du provider et permet au query
  // de se déclencher (cf. `enabled = query.length>=2 && summaryId>0`).
  const semanticSummaryId = (() => {
    const n = Number(effectiveId);
    return Number.isFinite(n) && n > 0 ? n : 0;
  })();

  return (
    <SemanticHighlighterProvider
      key={semanticSummaryId}
      summaryId={semanticSummaryId}
      initialQuery={q ?? ""}
      initialPassageId={highlight ?? null}
    >
      <View
        style={[
          styles.container,
          {
            backgroundColor: colors.bgPrimary,
            // En fullscreen : paddingBottom=0 pour que l'overlay absolu atteigne le bas de l'écran.
            // En mode normal : footprint partagé pour ne jamais cacher le dernier élément derrière la TabBar.
            paddingBottom: isFullscreen ? 0 : tabBarFootprint,
          },
        ]}
      >
        <DoodleBackground variant="analysis" density="low" />
        <StatusBar barStyle={isDark ? "light-content" : "dark-content"} />

        {/* Streaming Overlay */}
        {showStreamingOverlay && task && (
          <StreamingOverlay
            progress={task.progress}
            status={task.status}
            errorMessage={task.error}
            onComplete={handleOverlayComplete}
            onBackground={handleBackground}
            onCancel={handleCancelAnalysis}
            onRetry={handleRetryAnalysis}
            bottomInset={tabBarFootprint}
          />
        )}

        {/* ── En-tête : logo DeepSight (accueil), retour, actions ──
            Même élément en mode normal et plein écran : basculer ne remonte
            pas le reste de l'écran. */}
        <AppHeader
          showBack
          onBack={handleBack}
          title={summary?.title || "Analyse"}
          right={
            isFullscreen ? undefined : (
              <>
                {/* Recherche intra-analyse (Semantic Search V1) */}
                <HeaderIconButton
                  icon={searchBarVisible ? "close" : "search"}
                  onPress={() => setSearchBarVisible((v) => !v)}
                  accessibilityLabel={
                    searchBarVisible
                      ? "Fermer la recherche"
                      : "Rechercher dans cette analyse"
                  }
                />
                {canExport ? (
                  <HeaderIconButton
                    icon="share-outline"
                    onPress={() => setIsExportVisible(true)}
                    accessibilityLabel="Exporter l'analyse"
                  />
                ) : null}
                <HeaderIconButton
                  icon="add-circle-outline"
                  onPress={handleNewAnalysis}
                  accessibilityLabel="Nouvelle analyse"
                />
              </>
            )
          }
        />

        {/* Search bar intra-analyse — visible quand searchBarVisible=true */}
        {!isFullscreen && searchBarVisible && <IntraAnalysisSearchInput />}

        {/* Video Player — masqué en fullscreen.
          NB: la condition de visibilité (videoId valide, plateforme connue,
          thumbnail TikTok dispo) est gérée DANS VideoPlayer pour garantir un
          rendu null systématique si le contenu n'est pas affichable. */}
        {!isFullscreen && summary ? (
          summary.platform === "instagram" ||
          summary.platform === "facebook" ? (
            // Pas de lecteur intégré pour Meta : lien vers la vidéo d'origine.
            summary.video_url ? (
              <ExternalVideoLink
                platform={summary.platform}
                url={summary.video_url}
              />
            ) : null
          ) : (
            <VideoPlayer
              videoId={summary.videoId}
              title={summary.title}
              scrollY={scrollY}
              platform={summary.platform}
              thumbnail={summary.thumbnail}
            />
          )
        ) : null}

        {TabBar}

        {Pages}

        {/* Actions + question — masquées en fullscreen, repliées pendant
            la lecture (mode lecture ci-dessus). */}
        {!isFullscreen && summary ? (
          <Animated.View style={[styles.bottomBars, bottomBarsStyle]}>
            <View
              onLayout={(e) => {
                barsHeight.value = e.nativeEvent.layout.height;
              }}
            >
              <ActionBar
                summaryId={summary.id}
                title={summary.title}
                videoId={summary.videoId}
                isFavorite={isFavorite}
                onFavoriteChange={setIsFavorite}
              />
              <AskBar summaryId={summary.id} videoTitle={summary.title} />
            </View>
          </Animated.View>
        ) : null}

        {/* Export Menu */}
        {summary && (
          <ExportMenu
            summaryId={Number(summary.id)}
            videoTitle={summary.title || "analyse"}
            visible={isExportVisible}
            onClose={() => setIsExportVisible(false)}
          />
        )}

        {/* ── Semantic Search V1 — overlays intra-analyse ─────────────── */}
        {!isFullscreen && (
          <>
            {/*
            La nav bar des passages se place au-dessus des barres du bas
            (actions ~64 + question) quand l'analyse est affichée.
          */}
            <HighlightNavigationBar
              bottomOffset={
                summary
                  ? tabBarFootprint + 64 + ASK_BAR_HEIGHT + sp.md
                  : tabBarFootprint + 20
              }
            />
            <HighlightActionSheetController
              summaryId={Number(effectiveId) || 0}
            />
          </>
        )}
      </View>
    </SemanticHighlighterProvider>
  );
}

/**
 * Default export — alias direct de `AnalysisDetailScreenInner`.
 * Le `SemanticHighlighterProvider` est désormais instancié À L'INTÉRIEUR
 * d'Inner pour avoir accès à `effectiveId` (résolu après streaming d'un
 * task_id frais). Cf. fix bloquant #2 PR #298.
 */
export default function AnalysisDetailScreen() {
  return <AnalysisDetailScreenInner />;
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  // Headers
  header: {
    flexDirection: "row",
    alignItems: "center",
    paddingHorizontal: sp.md,
    paddingBottom: sp.sm,
  },
  iconButton: {
    width: 40,
    height: 40,
    alignItems: "center",
    justifyContent: "center",
  },
  headerTitle: {
    flex: 1,
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.lg,
    marginHorizontal: sp.sm,
  },
  // Tab bar
  tabBar: {
    flexDirection: "row",
    borderBottomWidth: 1,
    marginHorizontal: sp.lg,
    position: "relative",
    alignItems: "center",
  },
  tabButton: { flex: 1, paddingVertical: sp.md, alignItems: "center" },
  tabLabel: { fontFamily: fontFamily.body, fontSize: fontSize.sm },
  tabLabelActive: { fontFamily: fontFamily.bodySemiBold },
  tabIndicator: {
    position: "absolute",
    bottom: 0,
    left: 0,
    height: 2,
    borderRadius: 1,
  },
  expandButton: {
    position: "absolute",
    right: -sp.md,
    top: 0,
    bottom: 0,
    width: 40,
    alignItems: "center",
    justifyContent: "center",
  },
  // Pages
  pages: { flex: 1 },
  bottomBars: { overflow: "hidden" },
  page: { flex: 1, paddingTop: sp.md },
  // Sources tab
  sourcesScrollContent: {
    paddingHorizontal: sp.md,
    paddingBottom: sp["2xl"],
    gap: sp.md,
  },
  sourcesHeader: {
    alignItems: "flex-start",
    marginBottom: sp.sm,
  },
  sourcesEmpty: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
    gap: sp.md,
    paddingHorizontal: sp["3xl"],
  },
  sourcesEmptyText: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.base,
    textAlign: "center",
  },
  fullscreenHeader: {
    flexDirection: "row",
    alignItems: "center",
    paddingHorizontal: sp.md,
    paddingBottom: sp.sm,
  },
  // Error / action states
  errorContainer: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
    gap: sp.md,
    paddingHorizontal: sp["3xl"],
  },
  errorText: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.base,
    textAlign: "center",
  },
  actionButton: {
    flexDirection: "row",
    alignItems: "center",
    paddingVertical: sp.md,
    paddingHorizontal: sp["2xl"],
    borderRadius: borderRadius.lg,
  },
  actionButtonText: {
    fontFamily: fontFamily.bodyMedium,
    fontSize: fontSize.sm,
    color: "#ffffff",
  },
});
