import React, { useEffect, useState } from "react";
import { StyleSheet, Text, View } from "react-native";

import { api, DataStatusResponse } from "../api/client";
import { colors } from "../theme/colors";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

// "2026-12-09" -> "9 Dec 2026". Done by hand so it looks the same on every device.
export function formatAsOf(iso: string | null | undefined): string {
  if (!iso) return "unknown date";
  const [year, month, day] = iso.split("-").map(Number);
  if (!year || !month || !day) return iso;
  return `${day} ${MONTHS[month - 1]} ${year}`;
}

// Shown on a fund page: how old the prices are, and a warning if they are stale.
export function FreshnessNote({
  dataAsOf,
  isStale,
  notes = [],
}: {
  dataAsOf: string | null;
  isStale: boolean;
  notes?: string[];
}) {
  return (
    <View style={{ marginBottom: 16, marginTop: -8 }}>
      <Text style={styles.asOf}>Prices as of {formatAsOf(dataAsOf)}</Text>
      {isStale ? (
        <View style={styles.banner}>
          <Text style={styles.bannerText}>
            These prices may be out of date, so numbers here may not reflect today's value.
          </Text>
        </View>
      ) : null}
      {notes.map((note) => (
        <Text key={note} style={styles.adjustment}>
          Note: {note}
        </Text>
      ))}
    </View>
  );
}

// Shown at the top of Explore when the whole dataset is old or empty. Stays quiet otherwise,
// and if the status can't be fetched it says nothing rather than adding noise.
export function DataStatusBanner() {
  const [status, setStatus] = useState<DataStatusResponse | null>(null);

  useEffect(() => {
    api
      .getDataStatus()
      .then(setStatus)
      .catch(() => setStatus(null));
  }, []);

  if (!status || status.status === "fresh") return null;
  return (
    <View style={[styles.banner, { margin: 16, marginBottom: 0 }]}>
      <Text style={styles.bannerText}>{status.message}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  asOf: { color: colors.textSecondary, fontSize: 13 },
  adjustment: { color: colors.textSecondary, fontSize: 12, lineHeight: 17, marginTop: 6 },
  banner: {
    backgroundColor: "rgba(245, 158, 11, 0.15)",
    borderColor: colors.caution,
    borderWidth: 1,
    borderRadius: 8,
    padding: 10,
    marginTop: 8,
  },
  bannerText: { color: colors.caution, fontSize: 13, lineHeight: 18 },
});
