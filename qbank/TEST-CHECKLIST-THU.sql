-- مرجع پنجشنبه؛ فقط SELECT با هویت Reader. هر بلوک را جداگانه کامل اجرا کنید.
-- A1: امروز تهران؛ اعلان خودکار طبق راهنمای v17 حذف است.
EXECUTE AS USER = 'lunatech_local_reader';
BEGIN TRY
 DECLARE @TodayUTC datetime2 = DATEADD(MINUTE,-210,CONVERT(datetime2,CONVERT(date,DATEADD(MINUTE,210,SYSUTCDATETIME()))));
 SELECT ActivityTypeCode, COUNT(ActivityId) AS n
 FROM dbo.ActivityPointer
 WHERE CreatedOn>=@TodayUTC AND CreatedOn<DATEADD(DAY,1,@TodayUTC)
 AND ActivityTypeCode NOT IN (10119,10121)
 GROUP BY ActivityTypeCode ORDER BY n DESC;
 REVERT;
END TRY
BEGIN CATCH
 REVERT; THROW;
END CATCH;
GO
-- A2: ماه جاری شمسی در روز آزمون ۲۸ آبان؛ اگر ماه عوض شد مرزها را عوض کنید.
EXECUTE AS USER = 'lunatech_local_reader';
BEGIN TRY
 SELECT TOP(5) CreatedByName, COUNT(ActivityId) AS n
 FROM dbo.ActivityPointer
 WHERE CreatedOn>='2026-10-22T20:30:00' AND CreatedOn<'2026-11-21T20:30:00'
 AND ActivityTypeCode NOT IN (10119,10121)
 GROUP BY CreatedByName ORDER BY n DESC,CreatedByName;
 REVERT;
END TRY
BEGIN CATCH
 REVERT; THROW;
END CATCH;
GO
-- A4: انتظار فقط پیام است؛ هیچ SELECT دادهٔ CRM لازم نیست.
SELECT N'این نوع پرسش هنوز با داده‌های فعلی پشتیبانی نمی‌شود و در فاز بعد اضافه می‌شود.' AS ExpectedMessage;
GO
-- R04: رتبه جمعیت کامل؛ نام‌ها در چت از مسیر نمایش حل می‌شوند.
EXECUTE AS USER = 'lunatech_local_reader';
BEGIN TRY
 SELECT TOP(5) CustomerId, CustomerIdType, COUNT(IncidentId) AS n
 FROM dbo.Incident WHERE CustomerId IS NOT NULL
 GROUP BY CustomerId,CustomerIdType ORDER BY n DESC,CustomerId,CustomerIdType;
 REVERT;
END TRY
BEGIN CATCH
 REVERT; THROW;
END CATCH;
GO
-- A8: پس از افزودن دستی new_CaseTimers؛ شمارش ثبت‌های این ماه، بدون فرض واحد زمان.
EXECUTE AS USER = 'lunatech_local_reader';
BEGIN TRY
 SELECT COUNT(new_CaseTimersId) AS n FROM dbo.new_CaseTimers
 WHERE CreatedOn>='2026-10-22T20:30:00' AND CreatedOn<'2026-11-21T20:30:00';
 REVERT;
END TRY
BEGIN CATCH
 REVERT; THROW;
END CATCH;
GO
-- A1 مرحله ب: همان بلوک A1 ابتدای فایل دوباره اجرا شود.
-- R14: فرصت باز با قانون مالک
EXECUTE AS USER = 'lunatech_local_reader';
BEGIN TRY
 SELECT COUNT(OpportunityId) AS n FROM dbo.OpportunityBase WHERE StatusCode IN (1,2);
 SELECT Name FROM dbo.OpportunityBase WHERE StatusCode IN (1,2) ORDER BY CreatedOn DESC,OpportunityId DESC;
 REVERT;
END TRY
BEGIN CATCH
 REVERT; THROW;
END CATCH;
GO
