{{- define "arkaa-runtime.labels" -}}
app.kubernetes.io/name: {{ .Values.name }}
app.kubernetes.io/part-of: arkaa
arkaa.io/customer: {{ .Values.customer | quote }}
arkaa.io/profile: {{ .Values.profile | quote }}
{{- end }}

{{- /* The compact manifest the runtime reads (CompactManifest): only the runtime named compact. */}}
{{- define "arkaa-runtime.compactManifest" -}}
customer.yaml: |
  profile: compact
  runtimes:
    # The platform reads only the runtime named compact (CompactManifest).
    - name: compact
      modules: [{{ join ", " .Values.modules }}]
{{- end }}
