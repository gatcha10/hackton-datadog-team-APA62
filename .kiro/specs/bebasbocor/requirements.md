# Requirements Document

## Introduction

BebasBocor adalah sistem deteksi anomali biaya infrastruktur AWS secara real-time yang menggunakan AI agent berbasis Amazon Bedrock Nova Pro. Sistem ini dibangun sebagai agentic workflow di mana LLM mengendalikan proses pengambilan keputusan — mengambil data biaya dari AWS Cost Explorer, menganalisis anomali menggunakan reasoning LLM, menquery monitor Datadog via MCP server untuk korelasi alert infrastruktur, dan mengeksekusi remediasi otomatis (scale-down ASG, notifikasi SNS). Seluruh observability dikelola melalui Datadog LLM Observability dengan span decorators (@workflow, @llm, @tool, @task).

## Glossary

- **BebasBocor_Agent**: Aplikasi Python utama yang menjalankan agentic workflow untuk deteksi anomali biaya. Menggunakan boto3 untuk memanggil Amazon Bedrock dan ddtrace untuk observability.
- **Bedrock_Client**: Komponen yang berkomunikasi dengan Amazon Bedrock Runtime menggunakan model amazon.nova-pro-v1:0 untuk analisis dan reasoning.
- **Cost_Explorer_Tool**: Fungsi tool yang mengambil data biaya dari AWS Cost Explorer API, didekorasi dengan @tool span.
- **MCP_Client**: Komponen yang berkomunikasi dengan Datadog MCP Server melalui JSON-RPC untuk mengquery monitor dan alert, didekorasi dengan @tool span.
- **Remediation_Tool**: Fungsi tool yang mengeksekusi tindakan remediasi (scale-down ASG, publish SNS), didekorasi dengan @tool span.
- **LLMObs_Service**: Layanan Datadog LLM Observability (ddtrace.llmobs.LLMObs) dalam mode agentless yang menangkap seluruh span trace.
- **Workflow_Span**: Root span bertipe workflow yang melingkupi seluruh pipeline analisis biaya dari awal hingga akhir.
- **LLM_Span**: Span bertipe llm yang merekam setiap pemanggilan model Bedrock Nova Pro termasuk input prompt, output response, dan metadata token.
- **Tool_Span**: Span bertipe tool yang merekam eksekusi setiap tool call (Cost Explorer, MCP, Remediation).
- **Task_Span**: Span bertipe task yang merekam sub-tugas logis dalam workflow seperti parsing response atau formatting data.
- **Datadog_Dashboard**: Dashboard Datadog yang di-deploy via Terraform dengan minimal 3 widget untuk visualisasi metrik cost, token usage, latency, dan error rate.
- **Datadog_Monitor**: Monitor Datadog yang dikonfigurasi untuk mendeteksi error pada trace LLM dan memicu alert.
- **MCP_Server**: Datadog MCP Server yang diakses melalui endpoint JSON-RPC (https://mcp.datadoghq.com/api/unstable/mcp-server/mcp).
- **Terraform_Config**: File konfigurasi Terraform dengan Datadog provider untuk deployment dashboard dan monitor.
- **ASG_Target**: Auto Scaling Group yang ditandai sebagai target remediasi otomatis.
- **SNS_Topic**: Amazon SNS topic untuk mengirim notifikasi anomali dan permintaan eskalasi.

## Requirements

### Requirement 1: Pipeline Agentic Cost Analysis

**User Story:** Sebagai tim DevOps, saya ingin memiliki agentic workflow yang mengorkestrasikan seluruh proses analisis biaya secara end-to-end, sehingga sistem dapat secara otonom mendeteksi dan merespons anomali biaya.

#### Acceptance Criteria

1. THE BebasBocor_Agent SHALL menjalankan agentic workflow yang didekorasi dengan @workflow span sebagai root span, mencakup seluruh proses dari pengambilan data biaya hingga eksekusi remediasi
2. WHEN BebasBocor_Agent dieksekusi, THE BebasBocor_Agent SHALL menginisialisasi LLMObs_Service dengan parameter ml_app sesuai nama tim, DD_SITE "datadoghq.com", dan mode agentless enabled
3. WHEN workflow dimulai, THE BebasBocor_Agent SHALL mengirim prompt awal ke Bedrock_Client yang berisi instruksi untuk menganalisis biaya AWS, mendeteksi anomali, dan merekomendasikan tindakan remediasi
4. THE BebasBocor_Agent SHALL mengimplementasikan agentic loop di mana Bedrock_Client dapat memutuskan tool mana yang akan dipanggil berdasarkan reasoning, dan hasil tool dikembalikan ke Bedrock_Client untuk reasoning lanjutan hingga analisis selesai
5. WHEN agentic loop selesai, THE BebasBocor_Agent SHALL menghasilkan laporan akhir yang mencakup anomali yang ditemukan, tindakan remediasi yang dieksekusi, dan status keseluruhan workflow
6. THE Workflow_Span SHALL merekam durasi total eksekusi, jumlah iterasi agentic loop, dan status akhir workflow (success, partial_success, atau failed)

### Requirement 2: Ekstraksi Data Biaya AWS

**User Story:** Sebagai tim DevOps, saya ingin agent dapat mengambil data biaya terkini dari AWS Cost Explorer, sehingga analisis anomali didasarkan pada data pengeluaran aktual.

#### Acceptance Criteria

1. THE Cost_Explorer_Tool SHALL didekorasi dengan @tool span yang merekam input parameter dan output response
2. WHEN Bedrock_Client memutuskan untuk memanggil Cost_Explorer_Tool, THE Cost_Explorer_Tool SHALL mengambil data biaya dari AWS Cost Explorer API untuk periode 7 hari terakhir dengan granularitas DAILY dan tipe metrik UnblendedCost
3. WHEN Cost_Explorer_Tool dieksekusi, THE Cost_Explorer_Tool SHALL mengambil data biaya yang dikelompokkan berdasarkan dimensi SERVICE sehingga setiap layanan AWS memiliki nilai biaya terpisah
4. WHEN Cost_Explorer_Tool berhasil mengambil data, THE Cost_Explorer_Tool SHALL memformat response menjadi struktur JSON yang berisi daftar layanan, biaya per layanan per hari, dan total biaya kumulatif
5. IF Cost_Explorer_API mengembalikan error atau tidak merespons dalam waktu 30 detik, THEN THE Cost_Explorer_Tool SHALL mengembalikan error message yang deskriptif ke Bedrock_Client agar LLM dapat memutuskan langkah selanjutnya
6. THE Tool_Span untuk Cost_Explorer_Tool SHALL merekam nama tool, input parameters, output data, dan durasi eksekusi

### Requirement 3: Analisis Anomali Berbasis LLM

**User Story:** Sebagai tim DevOps, saya ingin AI agent menganalisis data biaya menggunakan reasoning LLM, sehingga anomali biaya dapat diidentifikasi dengan konteks dan penjelasan yang jelas.

#### Acceptance Criteria

1. THE Bedrock_Client SHALL berkomunikasi dengan model amazon.nova-pro-v1:0 melalui Amazon Bedrock Runtime API menggunakan boto3
2. WHEN Bedrock_Client menerima data biaya dari Cost_Explorer_Tool, THE Bedrock_Client SHALL menganalisis data tersebut untuk mengidentifikasi layanan dengan lonjakan biaya melebihi 20 persen dari rata-rata 7 hari sebelumnya
3. THE LLM_Span SHALL merekam setiap pemanggilan Bedrock_Client termasuk input prompt lengkap, output response, model_name "amazon.nova-pro-v1:0", model_provider "aws_bedrock", dan metadata token (input_tokens, output_tokens, total_tokens)
4. WHEN Bedrock_Client mendeteksi anomali, THE Bedrock_Client SHALL menghasilkan analisis yang mencakup nama layanan terpengaruh, persentase kenaikan biaya, kemungkinan penyebab, dan rekomendasi tindakan remediasi
5. IF Bedrock_Client menentukan bahwa diperlukan informasi tambahan dari Datadog monitor, THE Bedrock_Client SHALL memutuskan untuk memanggil MCP_Client sebagai langkah reasoning berikutnya
6. IF Bedrock Runtime API mengembalikan error (ThrottlingException, ModelTimeoutException, atau ValidationException), THEN THE BebasBocor_Agent SHALL mencatat error dalam LLM_Span dan melakukan retry maksimal 2 kali dengan exponential backoff dimulai dari 2 detik

### Requirement 4: Integrasi Datadog MCP Server

**User Story:** Sebagai tim DevOps, saya ingin agent dapat mengquery monitor Datadog melalui MCP server, sehingga anomali biaya dapat dikorelasikan dengan alert infrastruktur yang sedang aktif.

#### Acceptance Criteria

1. THE MCP_Client SHALL berkomunikasi dengan Datadog MCP Server melalui JSON-RPC pada endpoint https://mcp.datadoghq.com/api/unstable/mcp-server/mcp menggunakan DD_API_KEY dan DD_APP_KEY untuk autentikasi
2. THE MCP_Client SHALL didekorasi dengan @tool span yang merekam request dan response dari MCP Server
3. WHEN Bedrock_Client memutuskan untuk mengquery Datadog monitor, THE MCP_Client SHALL mengirim request JSON-RPC untuk mengambil daftar monitor yang sedang dalam status alert atau warning
4. WHEN MCP_Client menerima response dari MCP Server, THE MCP_Client SHALL memformat data monitor menjadi konteks yang dapat dipahami oleh Bedrock_Client untuk reasoning lanjutan
5. IF MCP_Server tidak merespons dalam waktu 30 detik atau mengembalikan error, THEN THE MCP_Client SHALL mengembalikan pesan error ke Bedrock_Client sehingga LLM dapat melanjutkan analisis tanpa data Datadog
6. THE Tool_Span untuk MCP_Client SHALL merekam method JSON-RPC yang dipanggil, parameter request, response data, dan durasi round-trip

### Requirement 5: Eksekusi Remediasi Otomatis

**User Story:** Sebagai tim DevOps, saya ingin agent dapat mengeksekusi tindakan remediasi berdasarkan rekomendasi LLM, sehingga lonjakan biaya dapat dimitigasi secara otomatis.

#### Acceptance Criteria

1. THE Remediation_Tool SHALL didekorasi dengan @tool span yang merekam tindakan remediasi yang dieksekusi dan hasilnya
2. WHEN Bedrock_Client merekomendasikan scale-down pada Auto Scaling Group, THE Remediation_Tool SHALL menurunkan desired capacity ASG_Target ke nilai minimum yang ditentukan menggunakan boto3 autoscaling client
3. WHEN Bedrock_Client merekomendasikan pengiriman notifikasi, THE Remediation_Tool SHALL mempublish pesan ke SNS_Topic yang berisi ringkasan anomali, layanan terpengaruh, dan tindakan yang diambil
4. THE Remediation_Tool SHALL hanya mengeksekusi tindakan pada ASG_Target yang memiliki tag "BebasBocor:Remediable" bernilai "true"
5. IF eksekusi remediasi gagal karena error AWS API (AccessDeniedException, ResourceNotFoundException, atau LimitExceededException), THEN THE Remediation_Tool SHALL mengembalikan pesan error ke Bedrock_Client dan mencatat kegagalan dalam Tool_Span
6. WHEN Remediation_Tool berhasil mengeksekusi tindakan, THE Remediation_Tool SHALL mengembalikan konfirmasi ke Bedrock_Client yang mencakup resource yang dimodifikasi, state sebelum dan sesudah perubahan, dan timestamp eksekusi

### Requirement 6: LLM Observability dan Tracing

**User Story:** Sebagai tim DevOps, saya ingin seluruh eksekusi agent terekam dalam Datadog LLM Observability, sehingga setiap langkah workflow dapat di-trace dan di-debug.

#### Acceptance Criteria

1. THE LLMObs_Service SHALL diinisialisasi dengan konfigurasi DD_LLMOBS_ENABLED=1, DD_LLMOBS_AGENTLESS_ENABLED=1, dan DD_LLMOBS_ML_APP sesuai nama tim
2. THE BebasBocor_Agent SHALL menggunakan span decorators dari ddtrace.llmobs.decorators: @workflow untuk root pipeline, @llm untuk setiap pemanggilan Bedrock, @tool untuk setiap tool call, dan @task untuk sub-tugas logis
3. WHEN sebuah LLM_Span dibuat, THE LLM_Span SHALL menyertakan metadata model_name, model_provider, input_data (prompt), output_data (response), dan metrics berupa input_tokens, output_tokens, dan total_tokens
4. WHEN sebuah Tool_Span dibuat, THE Tool_Span SHALL menyertakan metadata tool_name, input parameters, output data, dan status (success atau error)
5. THE Workflow_Span SHALL merekam seluruh child spans (LLM_Span, Tool_Span, Task_Span) sebagai tree hierarchy yang dapat divisualisasikan di Datadog LLM Observability UI
6. IF terjadi exception yang tidak tertangkap dalam span apapun, THEN THE LLMObs_Service SHALL merekam error tersebut dalam span yang bersangkutan dengan informasi error type, error message, dan stack trace

### Requirement 7: Dashboard dan Monitoring Datadog

**User Story:** Sebagai tim DevOps, saya ingin memiliki dashboard Datadog yang menampilkan metrik operasional agent, sehingga performa dan health sistem dapat dipantau secara visual.

#### Acceptance Criteria

1. THE Terraform_Config SHALL mendefinisikan Datadog dashboard menggunakan Datadog Terraform provider dengan minimal 4 widget: request rate per menit, P95 latency, total token usage, dan error rate
2. THE Datadog_Dashboard SHALL menampilkan widget request rate yang memvisualisasikan jumlah eksekusi workflow BebasBocor per interval waktu
3. THE Datadog_Dashboard SHALL menampilkan widget P95 latency yang memvisualisasikan waktu response percentile ke-95 dari pemanggilan Bedrock
4. THE Datadog_Dashboard SHALL menampilkan widget total tokens yang memvisualisasikan akumulasi input_tokens dan output_tokens dari seluruh LLM call
5. THE Datadog_Dashboard SHALL menampilkan widget error rate yang memvisualisasikan persentase span yang berakhir dengan status error
6. WHEN Terraform_Config berhasil di-apply, THE Datadog_Dashboard SHALL aktif dan menampilkan data live dari LLMObs traces dalam waktu maksimal 5 menit setelah deployment

### Requirement 8: Error Handling dan Alerting

**User Story:** Sebagai tim DevOps, saya ingin error ditangani secara graceful dan terlihat dalam trace, sehingga masalah dapat diidentifikasi dan di-resolve dengan cepat melalui alert otomatis.

#### Acceptance Criteria

1. WHEN terjadi error pada pemanggilan Bedrock Runtime API, THE BebasBocor_Agent SHALL menangkap exception secara graceful, merekam error dalam LLM_Span yang aktif, dan melanjutkan workflow dengan fallback response yang informatif
2. WHEN terjadi error pada Cost_Explorer_Tool atau Remediation_Tool, THE BebasBocor_Agent SHALL merekam error dalam Tool_Span yang aktif dan mengembalikan error context ke Bedrock_Client untuk reasoning alternatif
3. THE Terraform_Config SHALL mendefinisikan Datadog_Monitor yang memantau error rate pada trace BebasBocor dan memicu alert ketika error rate melebihi 10 persen dalam window 5 menit
4. WHEN Datadog_Monitor memicu alert, THE Datadog_Monitor SHALL mengirim notifikasi yang mencakup nama span yang error, error message, dan link ke trace di Datadog UI
5. THE Terraform_Config SHALL mendefinisikan monitor runbook yang berisi langkah-langkah troubleshooting untuk setiap jenis error yang mungkin terjadi (Bedrock throttling, Cost Explorer timeout, MCP connection failure)
6. IF seluruh retry untuk Bedrock_Client gagal, THEN THE BebasBocor_Agent SHALL mengakhiri workflow dengan status "failed", merekam ringkasan error dalam Workflow_Span, dan mengirim notifikasi kegagalan via SNS_Topic

### Requirement 9: Keamanan dan Konfigurasi Environment

**User Story:** Sebagai tim keamanan, saya ingin kredensial dan akses sistem dikonfigurasi secara aman dengan prinsip least privilege, sehingga risiko kebocoran data dan akses tidak sah diminimalkan.

#### Acceptance Criteria

1. THE BebasBocor_Agent SHALL membaca seluruh kredensial dan konfigurasi dari environment variables: DD_API_KEY, DD_APP_KEY, DD_SITE, DD_LLMOBS_ENABLED, DD_LLMOBS_AGENTLESS_ENABLED, DD_LLMOBS_ML_APP, AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, dan AWS_REGION
2. THE BebasBocor_Agent SHALL menggunakan python-dotenv untuk memuat environment variables dari file .env pada saat development, dan file .env SHALL tidak di-commit ke version control
3. THE IAM policy untuk BebasBocor_Agent SHALL memberikan izin read-only ke Cost Explorer API (ce:GetCostAndUsage, ce:GetCostForecast), izin invoke ke Bedrock Runtime (bedrock:InvokeModel) yang terbatas pada model amazon.nova-pro-v1:0, izin modifikasi ASG (autoscaling:UpdateAutoScalingGroup, autoscaling:SetDesiredCapacity) yang dibatasi pada resource dengan tag "BebasBocor:Remediable" bernilai "true", dan izin publish ke SNS topic dengan prefix "BebasBocor-"
4. IF BebasBocor_Agent mencoba mengakses resource AWS tanpa kredensial yang valid atau tanpa izin yang sesuai, THEN THE BebasBocor_Agent SHALL menangkap ClientError exception dan mencatat error "access denied" dalam span yang aktif tanpa mengekspos detail kredensial dalam log atau trace
5. THE BebasBocor_Agent SHALL tidak menyimpan atau meng-log nilai aktual dari DD_API_KEY, DD_APP_KEY, AWS_ACCESS_KEY_ID, atau AWS_SECRET_ACCESS_KEY dalam output apapun termasuk trace spans, log messages, dan error messages

### Requirement 10: Infrastruktur sebagai Kode

**User Story:** Sebagai tim DevOps, saya ingin seluruh konfigurasi Datadog dan infrastruktur pendukung dapat di-deploy secara otomatis menggunakan Terraform, sehingga deployment konsisten dan dapat direproduksi.

#### Acceptance Criteria

1. THE Terraform_Config SHALL mendefinisikan seluruh resource Datadog yang dibutuhkan dalam satu atau lebih file .tf, meliputi: datadog_dashboard, datadog_monitor, dan datadog_service_level_objective
2. THE Terraform_Config SHALL menerima variabel konfigurasi berupa dd_api_key (sensitive), dd_app_key (sensitive), ml_app_name (string), dan alert_notification_channel (string) dengan validasi tipe pada setiap variabel
3. WHEN Terraform_Config berhasil di-apply, THE sistem SHALL menghasilkan output berupa dashboard URL yang dapat diakses langsung dan monitor ID yang dapat digunakan untuk referensi programatik
4. THE Terraform_Config SHALL mendefinisikan Datadog SLO (Service Level Objective) dengan target availability 99 persen untuk workflow BebasBocor yang diukur berdasarkan rasio successful workflow spans terhadap total workflow spans dalam window 30 hari
5. IF terraform apply gagal pada tahap apapun, THEN THE Terraform_Config SHALL mendukung re-apply tanpa menyebabkan resource duplikat karena seluruh resource menggunakan unique identifier yang idempoten
6. THE Terraform_Config SHALL menyertakan alert policy yang mengirim notifikasi ke channel yang dikonfigurasi ketika SLO budget burn rate melebihi threshold yang ditentukan

