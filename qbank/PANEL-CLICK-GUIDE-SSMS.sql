-- فقط مرجع خواندنی؛ هر بلوک جدا اجرا شود. ماه جاری ۱ آبان تا زمان اجرای مرجع است.
-- A8 / یک سؤال از new_CaseTimers
EXECUTE AS USER = 'lunatech_local_reader';
BEGIN TRY
 SELECT COUNT(new_CaseTimersId) AS n FROM dbo.new_CaseTimers
 WHERE CreatedOn >= '2026-10-22T20:30:00' AND CreatedOn < SYSUTCDATETIME();
 REVERT;
END TRY
BEGIN CATCH
 REVERT; THROW;
END CATCH;
GO
-- A1 / امروز تهران، بر اساس CreatedOn؛ اعلان‌ها حذف‌اند.
EXECUTE AS USER = 'lunatech_local_reader';
BEGIN TRY
 DECLARE @TodayUTC datetime2 = DATEADD(MINUTE,-210,CONVERT(datetime2,CONVERT(date,DATEADD(MINUTE,210,SYSUTCDATETIME()))));
 SELECT ActivityTypeCode,COUNT(ActivityId) AS n FROM dbo.ActivityPointer
 WHERE CreatedOn >= @TodayUTC AND CreatedOn < SYSUTCDATETIME()
 AND ActivityTypeCode NOT IN (10119,10121)
 GROUP BY ActivityTypeCode ORDER BY n DESC;
 REVERT;
END TRY
BEGIN CATCH
 REVERT; THROW;
END CATCH;
GO
-- R04 / جمعیت کامل؛ بدون فیلتر مشتری یا زمان
EXECUTE AS USER = 'lunatech_local_reader';
BEGIN TRY
 SELECT TOP(5) CustomerId,CustomerIdType,COUNT(IncidentId) AS n FROM dbo.Incident
 WHERE CustomerId IS NOT NULL GROUP BY CustomerId,CustomerIdType
 ORDER BY n DESC,CustomerId,CustomerIdType;
 REVERT;
END TRY
BEGIN CATCH
 REVERT; THROW;
END CATCH;
GO
-- شاهد واحد زمان، اجراشده با Reader در ابزار ایجنت؛ محتوا فقط عدد و تاریخ بود.
-- نتایج خام ذخیره یا چاپ نشد؛ خلاصه در CASETIMERS-TIME-UNIT-EVIDENCE.json است.
-- SELECT TOP(20) new_TimeMin,new_StartTimer,new_StopTimer,new_durationseconds
-- FROM dbo.new_CaseTimers
-- WHERE new_TimeMin IS NOT NULL AND new_StartTimer IS NOT NULL AND new_StopTimer IS NOT NULL
-- ORDER BY CreatedOn DESC;
