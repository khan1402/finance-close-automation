section Section1;

shared ExportFolder = "\\wsl$\Ubuntu\home\zeeshan\finance-close-automation\data\exports\" meta [IsParameterQuery = true, Type = "Text", IsParameterQueryRequired = true];

shared dim_date = Parquet.Document(File.Contents(ExportFolder & "dim_date.parquet"));

shared dim_entity = Parquet.Document(File.Contents(ExportFolder & "dim_entity.parquet"));

shared dim_account = Parquet.Document(File.Contents(ExportFolder & "dim_account.parquet"));

shared dim_cost_center = Parquet.Document(File.Contents(ExportFolder & "dim_cost_center.parquet"));

shared dim_customer = Parquet.Document(File.Contents(ExportFolder & "dim_customer.parquet"));

shared fct_gl_actuals = Parquet.Document(File.Contents(ExportFolder & "fct_gl_actuals.parquet"));

shared fct_budget_vs_actual = Parquet.Document(File.Contents(ExportFolder & "fct_budget_vs_actual.parquet"));

shared fct_revenue_by_customer = Parquet.Document(File.Contents(ExportFolder & "fct_revenue_by_customer.parquet"));

shared fct_headcount = Parquet.Document(File.Contents(ExportFolder & "fct_headcount.parquet"));

shared close_exceptions = Parquet.Document(File.Contents(ExportFolder & "close_exceptions.parquet"));

shared close_recon_summary = Parquet.Document(File.Contents(ExportFolder & "close_recon_summary.parquet"));

shared close_explanations = Parquet.Document(File.Contents(ExportFolder & "close_explanations.parquet"));

shared close_posted_journals = Parquet.Document(File.Contents(ExportFolder & "close_posted_journals.parquet"));

shared close_audit_log = Parquet.Document(File.Contents(ExportFolder & "close_audit_log.parquet"));
