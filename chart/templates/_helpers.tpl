{{/* Common labels; pass a dict with "ctx" (root) and "name"/"component". */}}
{{- define "sensorhub.labels" -}}
app.kubernetes.io/name: {{ .name }}
app.kubernetes.io/component: {{ .component }}
app.kubernetes.io/part-of: sensorhub
app.kubernetes.io/instance: {{ .ctx.Release.Name }}
app.kubernetes.io/version: {{ .ctx.Chart.AppVersion | quote }}
helm.sh/chart: {{ .ctx.Chart.Name }}-{{ .ctx.Chart.Version }}
{{- end }}

{{/* Image reference: digest wins over tag (immutable artifact). */}}
{{- define "sensorhub.image" -}}
{{- if .Values.image.digest -}}
{{ .Values.image.repository }}@{{ .Values.image.digest }}
{{- else -}}
{{ .Values.image.repository }}:{{ .Values.image.tag }}
{{- end -}}
{{- end }}

{{/* Pod-level hardening shared by every app pod ("restricted" profile). */}}
{{- define "sensorhub.podSecurity" -}}
# No legacy service-link env vars: a Service named sensorhub-worker-metrics
# would inject SENSORHUB_WORKER_METRICS_PORT=tcp://... and clash with the
# app's own SENSORHUB_* settings (this crashed the first deployment).
enableServiceLinks: false
securityContext:
  runAsNonRoot: true
  runAsUser: 10001
  runAsGroup: 10001
  seccompProfile: { type: RuntimeDefault }
{{- end }}

{{- define "sensorhub.containerSecurity" -}}
securityContext:
  allowPrivilegeEscalation: false
  readOnlyRootFilesystem: true
  capabilities: { drop: ["ALL"] }
{{- end }}

{{/* Database connection, built from the secret's password. */}}
{{- define "sensorhub.dbEnv" -}}
- name: POSTGRES_PASSWORD
  valueFrom: { secretKeyRef: { name: {{ .Values.existingSecret }}, key: postgres-password } }
- name: SENSORHUB_DATABASE_URL
  value: postgresql+psycopg://sensorhub:$(POSTGRES_PASSWORD)@postgres:5432/sensorhub
{{- end }}

{{- define "sensorhub.adminTokenEnv" -}}
- name: SENSORHUB_ADMIN_TOKEN
  valueFrom: { secretKeyRef: { name: {{ .Values.existingSecret }}, key: admin-token } }
{{- end }}
