import React, { useEffect, useRef, useState } from "react";
import {
  View,
  Text,
  StyleSheet,
  TouchableOpacity,
  Modal,
  ScrollView,
  ActivityIndicator,
  Linking,
} from "react-native";
import { Ionicons } from "@expo/vector-icons";
import * as Haptics from "expo-haptics";
import { useTheme } from "../../contexts/ThemeContext";
import { videoApi } from "../../services/api";
import { Spacing, Typography, BorderRadius } from "../../constants/theme";

interface EnrichmentResult {
  title: string;
  content: string;
  sources?: Array<{
    title: string;
    url: string;
  }>;
}

interface WebEnrichmentProps {
  summaryId: string;
  conceptName?: string;
  disabled?: boolean;
  compact?: boolean;
  /** Option choisie au lancement : résultats préparés sans ouvrir la fenêtre. */
  prefetch?: boolean;
}

const formatEnrichmentFromConcepts = (
  concepts: Array<{
    term: string;
    definition: string;
    sources: string[];
    category_icon: string;
  }>,
  conceptName?: string,
): EnrichmentResult => {
  const title = conceptName || "Enrichissement web";
  const parts: string[] = [];
  const sources: Array<{ title: string; url: string }> = [];

  for (const concept of concepts) {
    parts.push(
      `${concept.category_icon} ${concept.term}\n${concept.definition}`,
    );
    for (const src of concept.sources || []) {
      if (src.startsWith("http")) {
        sources.push({ title: src, url: src });
      }
    }
  }

  return {
    title,
    content: parts.join("\n\n") || "Aucun concept enrichi disponible.",
    sources,
  };
};

export const WebEnrichment: React.FC<WebEnrichmentProps> = ({
  summaryId,
  conceptName,
  disabled = false,
  compact = false,
  prefetch = false,
}) => {
  const { colors } = useTheme();
  const [isLoading, setIsLoading] = useState(false);
  const [showModal, setShowModal] = useState(false);
  const [result, setResult] = useState<EnrichmentResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Résultats préparés (option du lancement) : le bouton les ouvre aussitôt.
  const openWhenDone = useRef(true);

  const runEnrich = async (open: boolean) => {
    openWhenDone.current = open;
    setIsLoading(true);
    setError(null);
    if (open) Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium);

    try {
      const response = await videoApi.webEnrich(summaryId);
      const parsed = formatEnrichmentFromConcepts(
        response.concepts || [],
        conceptName,
      );
      setResult(parsed);
      if (openWhenDone.current) setShowModal(true);
    } catch (err: any) {
      setError(err.message || "Impossible d'enrichir le contenu");
      if (openWhenDone.current) setShowModal(true);
    } finally {
      setIsLoading(false);
    }
  };

  const handleEnrich = async () => {
    if (disabled) return;
    if (result && !error) {
      setShowModal(true);
      return;
    }
    if (isLoading) {
      openWhenDone.current = true;
      return;
    }
    void runEnrich(true);
  };

  const prefetched = useRef(false);
  useEffect(() => {
    if (!prefetch || disabled || prefetched.current) return;
    prefetched.current = true;
    void runEnrich(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [prefetch, disabled]);

  const handleOpenUrl = (url: string) => {
    Linking.openURL(url);
  };

  if (compact) {
    return (
      <>
        <TouchableOpacity
          style={[
            styles.compactButton,
            { backgroundColor: `${colors.accentInfo}20` },
          ]}
          onPress={handleEnrich}
          disabled={disabled || isLoading}
        >
          {isLoading ? (
            <ActivityIndicator size="small" color={colors.accentInfo} />
          ) : (
            <Ionicons
              name="globe-outline"
              size={16}
              color={colors.accentInfo}
            />
          )}
          <Text
            style={[styles.compactButtonText, { color: colors.accentInfo }]}
          >
            Enrichir
          </Text>
        </TouchableOpacity>

        <EnrichmentModal
          visible={showModal}
          onClose={() => setShowModal(false)}
          result={result}
          error={error}
          onOpenUrl={handleOpenUrl}
          colors={colors}
        />
      </>
    );
  }

  return (
    <>
      <TouchableOpacity
        style={[
          styles.button,
          { backgroundColor: colors.bgElevated },
          disabled && styles.buttonDisabled,
        ]}
        onPress={handleEnrich}
        disabled={disabled || isLoading}
      >
        <View
          style={[
            styles.iconContainer,
            { backgroundColor: `${colors.accentInfo}20` },
          ]}
        >
          {isLoading ? (
            <ActivityIndicator size="small" color={colors.accentInfo} />
          ) : (
            <Ionicons
              name="globe-outline"
              size={24}
              color={colors.accentInfo}
            />
          )}
        </View>
        <View style={styles.textContainer}>
          <Text style={[styles.title, { color: colors.textPrimary }]}>
            Enrichissement web
          </Text>
          <Text style={[styles.subtitle, { color: colors.textSecondary }]}>
            {result && !error
              ? "Résultats prêts — touche pour les voir"
              : "Informations complémentaires du web"}
          </Text>
        </View>
        <Ionicons
          name="chevron-forward"
          size={20}
          color={colors.textTertiary}
        />
      </TouchableOpacity>

      <EnrichmentModal
        visible={showModal}
        onClose={() => setShowModal(false)}
        result={result}
        error={error}
        onOpenUrl={handleOpenUrl}
        colors={colors}
      />
    </>
  );
};

// Separate modal component for reuse
const EnrichmentModal: React.FC<{
  visible: boolean;
  onClose: () => void;
  result: EnrichmentResult | null;
  error: string | null;
  onOpenUrl: (url: string) => void;
  colors: any;
}> = ({ visible, onClose, result, error, onOpenUrl, colors }) => (
  <Modal
    visible={visible}
    animationType="slide"
    presentationStyle="pageSheet"
    onRequestClose={onClose}
  >
    <View
      style={[styles.modalContainer, { backgroundColor: colors.bgPrimary }]}
    >
      {/* Header */}
      <View style={[styles.modalHeader, { borderBottomColor: colors.border }]}>
        <Text style={[styles.modalTitle, { color: colors.textPrimary }]}>
          {result?.title || "Enrichissement web"}
        </Text>
        <TouchableOpacity onPress={onClose} style={styles.closeButton}>
          <Ionicons name="close" size={24} color={colors.textPrimary} />
        </TouchableOpacity>
      </View>

      <ScrollView
        style={styles.modalContent}
        contentContainerStyle={styles.modalContentContainer}
      >
        {error ? (
          <View style={styles.errorContainer}>
            <Ionicons
              name="alert-circle"
              size={48}
              color={colors.accentError}
            />
            <Text style={[styles.errorText, { color: colors.textPrimary }]}>
              {error}
            </Text>
          </View>
        ) : result ? (
          <>
            <Text style={[styles.contentText, { color: colors.textPrimary }]}>
              {result.content}
            </Text>

            {result.sources && result.sources.length > 0 && (
              <View style={styles.sourcesSection}>
                <Text
                  style={[styles.sourcesTitle, { color: colors.textSecondary }]}
                >
                  Sources
                </Text>
                {result.sources.map((source, index) => (
                  <TouchableOpacity
                    key={index}
                    style={[
                      styles.sourceCard,
                      { backgroundColor: colors.bgSecondary },
                    ]}
                    onPress={() => onOpenUrl(source.url)}
                  >
                    <Ionicons
                      name="link-outline"
                      size={16}
                      color={colors.accentPrimary}
                    />
                    <Text
                      style={[
                        styles.sourceText,
                        { color: colors.accentPrimary },
                      ]}
                      numberOfLines={2}
                    >
                      {source.title}
                    </Text>
                    <Ionicons
                      name="open-outline"
                      size={16}
                      color={colors.textTertiary}
                    />
                  </TouchableOpacity>
                ))}
              </View>
            )}

            <Text style={[styles.disclaimer, { color: colors.textTertiary }]}>
              Ces informations proviennent de sources externes et peuvent
              nécessiter une vérification.
            </Text>
          </>
        ) : (
          <View style={styles.emptyContainer}>
            <ActivityIndicator size="large" color={colors.accentPrimary} />
            <Text style={[styles.emptyText, { color: colors.textSecondary }]}>
              Chargement...
            </Text>
          </View>
        )}
      </ScrollView>
    </View>
  </Modal>
);

const styles = StyleSheet.create({
  button: {
    flexDirection: "row",
    alignItems: "center",
    padding: Spacing.md,
    borderRadius: BorderRadius.lg,
    gap: Spacing.md,
  },
  buttonDisabled: {
    opacity: 0.5,
  },
  iconContainer: {
    width: 48,
    height: 48,
    borderRadius: BorderRadius.md,
    alignItems: "center",
    justifyContent: "center",
  },
  textContainer: {
    flex: 1,
  },
  title: {
    fontSize: Typography.fontSize.base,
    fontFamily: Typography.fontFamily.bodySemiBold,
  },
  subtitle: {
    fontSize: Typography.fontSize.xs,
    fontFamily: Typography.fontFamily.body,
    marginTop: 2,
  },
  compactButton: {
    flexDirection: "row",
    alignItems: "center",
    paddingVertical: Spacing.xs,
    paddingHorizontal: Spacing.sm,
    borderRadius: BorderRadius.sm,
    gap: Spacing.xs,
  },
  compactButtonText: {
    fontSize: Typography.fontSize.xs,
    fontFamily: Typography.fontFamily.bodyMedium,
  },
  modalContainer: {
    flex: 1,
  },
  modalHeader: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    padding: Spacing.md,
    borderBottomWidth: 1,
  },
  modalTitle: {
    fontSize: Typography.fontSize.lg,
    fontFamily: Typography.fontFamily.bodySemiBold,
    flex: 1,
  },
  closeButton: {
    padding: Spacing.xs,
  },
  modalContent: {
    flex: 1,
  },
  modalContentContainer: {
    padding: Spacing.md,
    paddingBottom: Spacing.xxl,
  },
  contentText: {
    fontSize: Typography.fontSize.base,
    fontFamily: Typography.fontFamily.body,
    lineHeight: Typography.fontSize.base * 1.6,
  },
  sourcesSection: {
    marginTop: Spacing.xl,
  },
  sourcesTitle: {
    fontSize: Typography.fontSize.sm,
    fontFamily: Typography.fontFamily.bodySemiBold,
    marginBottom: Spacing.sm,
  },
  sourceCard: {
    flexDirection: "row",
    alignItems: "center",
    padding: Spacing.md,
    borderRadius: BorderRadius.md,
    marginBottom: Spacing.sm,
    gap: Spacing.sm,
  },
  sourceText: {
    flex: 1,
    fontSize: Typography.fontSize.sm,
    fontFamily: Typography.fontFamily.body,
  },
  disclaimer: {
    fontSize: Typography.fontSize.xs,
    fontFamily: Typography.fontFamily.body,
    fontStyle: "italic",
    marginTop: Spacing.xl,
    textAlign: "center",
  },
  errorContainer: {
    alignItems: "center",
    paddingVertical: Spacing.xxl,
  },
  errorText: {
    fontSize: Typography.fontSize.base,
    fontFamily: Typography.fontFamily.body,
    marginTop: Spacing.md,
    textAlign: "center",
  },
  emptyContainer: {
    alignItems: "center",
    paddingVertical: Spacing.xxl,
  },
  emptyText: {
    fontSize: Typography.fontSize.base,
    fontFamily: Typography.fontFamily.body,
    marginTop: Spacing.md,
  },
});

export default WebEnrichment;
