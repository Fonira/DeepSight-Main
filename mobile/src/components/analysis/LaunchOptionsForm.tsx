/**
 * Options de l'analyse, présentées avant chaque lancement : mode, langue de
 * la synthèse, options supplémentaires (sources scientifiques OpenAlex,
 * recherche approfondie, vérification des faits, définitions enrichies).
 *
 * Les options non incluses dans l'offre de l'utilisateur sont verrouillées
 * (cadenas + offre requise) ; les toucher propose de voir les offres.
 */

import React, { useCallback, useState } from "react";
import { View, Text, Pressable, Switch, StyleSheet, Alert } from "react-native";
import { Ionicons } from "@expo/vector-icons";
import { useRouter } from "expo-router";
import { LinearGradient } from "expo-linear-gradient";
import { useTheme } from "@/contexts/ThemeContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { useAuth } from "@/contexts/AuthContext";
import { hasFeature, type PlanFeatures } from "@/config/planPrivileges";
import type {
  AnalysisExtras,
  AnalysisLanguage,
  AnalysisMode,
  LaunchOptions,
} from "@/utils/launchOptions";
import { haptics } from "@/utils/haptics";
import { sp, borderRadius } from "@/theme/spacing";
import { fontFamily, fontSize } from "@/theme/typography";
import { palette } from "@/theme/colors";

type ExtraKey = keyof AnalysisExtras | "deepResearch";

interface LaunchOptionsFormProps {
  initial: LaunchOptions;
  onConfirm: (options: LaunchOptions) => void;
  onCancel?: () => void;
  confirmLabel?: string;
  /** Fond sombre fixe (écran de partage) : textes clairs. */
  dark?: boolean;
}

/** Offre minimale qui inclut une fonctionnalité (null : toutes). */
function requiredPlan(feature: keyof PlanFeatures): "Pro" | "Expert" | null {
  if (hasFeature("free", feature)) return null;
  return hasFeature("pro", feature) ? "Pro" : "Expert";
}

export const LaunchOptionsForm: React.FC<LaunchOptionsFormProps> = ({
  initial,
  onConfirm,
  onCancel,
  confirmLabel,
  dark = false,
}) => {
  const { colors } = useTheme();
  const { tr } = useLanguage();
  const { user } = useAuth();
  const router = useRouter();
  const [options, setOptions] = useState<LaunchOptions>(initial);

  const plan = user?.plan;
  const isAdmin = Boolean(user?.is_admin);
  const allowed = useCallback(
    (feature: keyof PlanFeatures | null) =>
      feature === null || isAdmin || hasFeature(plan, feature),
    [plan, isAdmin],
  );

  const text = dark ? "#ffffff" : colors.textPrimary;
  const subtle = dark ? "rgba(255,255,255,0.65)" : colors.textTertiary;
  const cardBg = dark ? "rgba(255,255,255,0.06)" : colors.bgElevated;
  const border = dark ? "rgba(255,255,255,0.12)" : colors.border;

  const modes: Array<{ id: AnalysisMode; label: string; hint: string }> = [
    {
      id: "accessible",
      label: tr("Accessible", "Accessible"),
      hint: tr(
        "L'essentiel, en mots simples",
        "The key points, in plain words",
      ),
    },
    {
      id: "standard",
      label: tr("Standard", "Standard"),
      hint: tr("Équilibré, avec les nuances", "Balanced, with nuances"),
    },
    {
      id: "expert",
      label: tr("Expert", "Expert"),
      hint: tr("Détaillé : sources, limites", "In depth: sources, limits"),
    },
  ];
  const languages: Array<{ id: AnalysisLanguage; label: string }> = [
    { id: "fr", label: "Français" },
    { id: "en", label: "English" },
  ];
  const extras: Array<{
    key: ExtraKey;
    feature: keyof PlanFeatures | null;
    icon: keyof typeof Ionicons.glyphMap;
    title: string;
    hint: string;
  }> = [
    {
      key: "academic",
      feature: "academicSearch",
      icon: "school-outline",
      title: tr(
        "Sources scientifiques (OpenAlex)",
        "Scientific sources (OpenAlex)",
      ),
      hint: tr(
        "Articles liés à la vidéo : OpenAlex, Semantic Scholar, arXiv",
        "Papers related to the video: OpenAlex, Semantic Scholar, arXiv",
      ),
    },
    {
      key: "deepResearch",
      feature: "deepResearch",
      icon: "globe-outline",
      title: tr("Recherche approfondie", "Deep research"),
      hint: tr(
        "Croise l'analyse avec des sources web",
        "Cross-checks the analysis with web sources",
      ),
    },
    {
      key: "factCheck",
      feature: "factCheckBasic",
      icon: "shield-checkmark-outline",
      title: tr("Vérification des faits", "Fact-check"),
      hint: tr(
        "Fiabilité des affirmations clés",
        "Reliability of the key claims",
      ),
    },
    {
      key: "webEnrich",
      feature: null,
      icon: "book-outline",
      title: tr("Définitions enrichies", "Enriched definitions"),
      hint: tr(
        "Les notions clés expliquées, avec des sources",
        "Key notions explained, with sources",
      ),
    },
  ];

  const isOn = (key: ExtraKey) =>
    key === "deepResearch" ? options.deepResearch : options.extras[key];

  const setExtra = (key: ExtraKey, value: boolean) => {
    setOptions((prev) =>
      key === "deepResearch"
        ? { ...prev, deepResearch: value }
        : { ...prev, extras: { ...prev.extras, [key]: value } },
    );
  };

  const showPlans = (title: string, planName: string) => {
    Alert.alert(
      title,
      tr(
        `Cette option est incluse dans l'offre ${planName}.`,
        `This option is included in the ${planName} plan.`,
      ),
      [
        { text: tr("Plus tard", "Later"), style: "cancel" },
        {
          text: tr("Voir les offres", "See plans"),
          onPress: () => {
            onCancel?.();
            router.push("/(tabs)/subscription" as never);
          },
        },
      ],
    );
  };

  return (
    <View style={styles.container} testID="launch-options-form">
      <Text style={[styles.sectionTitle, { color: text }]}>
        {tr("Mode d'analyse", "Analysis mode")}
      </Text>
      <View style={styles.modeRow}>
        {modes.map((mode) => {
          const selected = options.mode === mode.id;
          return (
            <Pressable
              key={mode.id}
              onPress={() => {
                void haptics.selection();
                setOptions((prev) => ({ ...prev, mode: mode.id }));
              }}
              style={[
                styles.modeCard,
                {
                  backgroundColor: selected ? palette.indigo + "26" : cardBg,
                  borderColor: selected ? palette.indigo : border,
                },
              ]}
              accessibilityRole="radio"
              accessibilityState={{ selected }}
              accessibilityLabel={`${mode.label} — ${mode.hint}`}
              testID={`launch-mode-${mode.id}`}
            >
              <Text style={[styles.modeLabel, { color: text }]}>
                {mode.label}
              </Text>
              <Text style={[styles.modeHint, { color: subtle }]}>
                {mode.hint}
              </Text>
            </Pressable>
          );
        })}
      </View>

      <Text style={[styles.sectionTitle, { color: text }]}>
        {tr("Langue de la synthèse", "Summary language")}
      </Text>
      <View style={styles.langRow}>
        {languages.map((lang) => {
          const selected = options.language === lang.id;
          return (
            <Pressable
              key={lang.id}
              onPress={() => {
                void haptics.selection();
                setOptions((prev) => ({ ...prev, language: lang.id }));
              }}
              style={[
                styles.langChip,
                {
                  backgroundColor: selected ? palette.indigo + "26" : cardBg,
                  borderColor: selected ? palette.indigo : border,
                },
              ]}
              accessibilityRole="radio"
              accessibilityState={{ selected }}
              accessibilityLabel={lang.label}
              testID={`launch-lang-${lang.id}`}
            >
              <Text style={[styles.langLabel, { color: text }]}>
                {lang.label}
              </Text>
            </Pressable>
          );
        })}
      </View>

      <Text style={[styles.sectionTitle, { color: text }]}>
        {tr("Options supplémentaires", "Extra options")}
      </Text>
      <View
        style={[
          styles.extrasCard,
          { backgroundColor: cardBg, borderColor: border },
        ]}
      >
        {extras.map((extra, index) => {
          const planName = extra.feature ? requiredPlan(extra.feature) : null;
          const unlocked = allowed(extra.feature);
          const on = unlocked && isOn(extra.key);
          return (
            <Pressable
              key={extra.key}
              onPress={() => {
                if (!unlocked) {
                  showPlans(extra.title, planName ?? "Pro");
                  return;
                }
                void haptics.selection();
                setExtra(extra.key, !on);
              }}
              style={[
                styles.extraRow,
                index > 0 && {
                  borderTopWidth: StyleSheet.hairlineWidth,
                  borderTopColor: border,
                },
              ]}
              accessibilityRole="switch"
              accessibilityState={{ checked: on, disabled: !unlocked }}
              accessibilityLabel={extra.title}
              testID={`launch-extra-${extra.key}`}
            >
              <Ionicons name={extra.icon} size={20} color={palette.indigo} />
              <View style={styles.extraText}>
                <Text style={[styles.extraTitle, { color: text }]}>
                  {extra.title}
                </Text>
                <Text style={[styles.extraHint, { color: subtle }]}>
                  {extra.hint}
                </Text>
              </View>
              {unlocked ? (
                <Switch
                  value={on}
                  onValueChange={(value) => setExtra(extra.key, value)}
                  trackColor={{ true: palette.indigo }}
                  accessibilityLabel={extra.title}
                />
              ) : (
                <View style={[styles.planBadge, { borderColor: palette.gold }]}>
                  <Ionicons name="lock-closed" size={11} color={palette.gold} />
                  <Text style={[styles.planBadgeText, { color: palette.gold }]}>
                    {planName}
                  </Text>
                </View>
              )}
            </Pressable>
          );
        })}
      </View>

      <Pressable
        onPress={() => {
          void haptics.light();
          onConfirm(options);
        }}
        style={({ pressed }) => [styles.cta, pressed && { opacity: 0.85 }]}
        accessibilityRole="button"
        accessibilityLabel={
          confirmLabel ?? tr("Lancer l'analyse", "Start the analysis")
        }
        testID="launch-confirm"
      >
        <LinearGradient
          colors={[palette.indigo, palette.violet]}
          start={{ x: 0, y: 0 }}
          end={{ x: 1, y: 1 }}
          style={styles.ctaContent}
        >
          <Ionicons name="sparkles" size={18} color="#ffffff" />
          <Text style={styles.ctaText}>
            {confirmLabel ?? tr("Lancer l'analyse", "Start the analysis")}
          </Text>
        </LinearGradient>
      </Pressable>
      {onCancel ? (
        <Pressable
          onPress={onCancel}
          style={styles.cancel}
          accessibilityRole="button"
          testID="launch-cancel"
        >
          <Text style={[styles.cancelText, { color: subtle }]}>
            {tr("Annuler", "Cancel")}
          </Text>
        </Pressable>
      ) : null}
    </View>
  );
};

const styles = StyleSheet.create({
  container: {
    gap: sp.sm,
  },
  sectionTitle: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.sm,
    marginTop: sp.sm,
  },
  modeRow: {
    flexDirection: "row",
    gap: sp.sm,
  },
  modeCard: {
    flex: 1,
    borderWidth: 1,
    borderRadius: borderRadius.lg,
    paddingVertical: sp.sm,
    paddingHorizontal: sp.sm,
    gap: 2,
  },
  modeLabel: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.sm,
  },
  modeHint: {
    fontFamily: fontFamily.body,
    fontSize: fontSize["2xs"],
  },
  langRow: {
    flexDirection: "row",
    gap: sp.sm,
  },
  langChip: {
    flex: 1,
    alignItems: "center",
    borderWidth: 1,
    borderRadius: borderRadius.full,
    paddingVertical: sp.sm,
  },
  langLabel: {
    fontFamily: fontFamily.bodyMedium,
    fontSize: fontSize.sm,
  },
  extrasCard: {
    borderWidth: 1,
    borderRadius: borderRadius.lg,
  },
  extraRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: sp.md,
    paddingVertical: sp.sm,
    paddingHorizontal: sp.md,
    minHeight: 56,
  },
  extraText: {
    flex: 1,
    gap: 2,
  },
  extraTitle: {
    fontFamily: fontFamily.bodyMedium,
    fontSize: fontSize.sm,
  },
  extraHint: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.xs,
  },
  planBadge: {
    flexDirection: "row",
    alignItems: "center",
    gap: 3,
    borderWidth: 1,
    borderRadius: borderRadius.full,
    paddingHorizontal: sp.sm,
    paddingVertical: 2,
  },
  planBadgeText: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize["2xs"],
  },
  cta: {
    marginTop: sp.md,
    borderRadius: borderRadius.full,
    overflow: "hidden",
  },
  ctaContent: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    gap: sp.sm,
    paddingVertical: sp.md,
  },
  ctaText: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.base,
    color: "#ffffff",
  },
  cancel: {
    alignItems: "center",
    paddingVertical: sp.sm,
  },
  cancelText: {
    fontFamily: fontFamily.bodyMedium,
    fontSize: fontSize.sm,
  },
});

export default LaunchOptionsForm;
