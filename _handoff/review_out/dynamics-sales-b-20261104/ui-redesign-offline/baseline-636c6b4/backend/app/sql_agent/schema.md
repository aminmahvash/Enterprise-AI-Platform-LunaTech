# اسکیمای دیتابیس CRM برای عامل Text-to-SQL

این فایل به‌صورت خودکار توسط `scripts/generate_schema.py` از `INFORMATION_SCHEMA` دیتابیس `LunaGroup_MSCRM` تولید شده است. **دستی ویرایش نکنید** -- اسکریپت را دوباره اجرا کنید.

این اسکیما فقط شامل جداولی است که ابزارهای قطعی فعلی پروژه از آن‌ها استفاده می‌کنند (Incident) به‌همراه دو جدول مرجع Account و SystemUser که برای نگاشت CustomerId/OwnerId لازم‌اند.

## dbo.Incident

تیکت/کیس CRM (Dynamics 365 Case). جدول اصلی برای سؤالات آماری/تحلیلی.

تعداد کل ستون‌ها: 144

### ستون‌های کلیدی

| ستون | نوع داده | توضیح فارسی |
|---|---|---|
| TicketNumber | nvarchar | شماره تیکت/کیس (شناسه قابل‌مشاهده برای کاربر، مثل CAS-00001-X1Y2Z3) |
| Title | nvarchar | عنوان تیکت |
| Description | nvarchar | شرح/متن تیکت |
| CreatedOn | datetime | تاریخ و زمان ایجاد رکورد (UTC) |
| ModifiedOn | datetime | تاریخ و زمان آخرین تغییر رکورد (UTC) |
| StateCode | int | وضعیت کلی رکورد (کد عددی؛ Dynamics: 0=Active, 1=Resolved, 2=Cancelled) |
| StatusCode | int | وضعیت تفصیلی رکورد (کد عددی زیرمجموعه‌ی statecode) |
| PriorityCode | int | اولویت تیکت (کد عددی؛ معمولاً 1=High, 2=Normal, 3=Low) |
| CustomerId | uniqueidentifier | شناسهٔ GUID مشتری (Account) مرتبط با تیکت |
| CustomerIdName | nvarchar | نام نمایشی مشتری (Account) مرتبط با تیکت |
| OwnerId | uniqueidentifier | شناسهٔ GUID کاربر/تیم مالک تیکت |
| OwnerIdName | nvarchar | نام نمایشی مالک تیکت (کارشناس یا تیم پاسخ‌گو) |
| ResolveBy | datetime | مهلت تعیین‌شده برای حل تیکت (SLA) |
| new_Resolvedate | datetime | تاریخ حل واقعی تیکت (فیلد سفارشی new_) |
| new_Resolved | bit | پرچم بولی نشان‌دهندهٔ اینکه تیکت حل شده است یا نه (فیلد سفارشی) |
| CaseTypeCode | int | نوع کیس (کد عددی) |
| CaseOriginCode | int | کانال ثبت تیکت (تلفن، ایمیل، وب و ...) |
| PrimaryContactId | uniqueidentifier | شناسهٔ GUID تماس اصلی مرتبط با تیکت |

### سایر ستون‌ها (بدون توضیح تفصیلی)

| ستون | نوع داده |
|---|---|
| CreatedByName | nvarchar |
| CreatedByYomiName | nvarchar |
| CreatedOnBehalfByName | nvarchar |
| CreatedOnBehalfByYomiName | nvarchar |
| ModifiedByName | nvarchar |
| ModifiedByYomiName | nvarchar |
| ModifiedOnBehalfByName | nvarchar |
| ModifiedOnBehalfByYomiName | nvarchar |
| SLAName | nvarchar |
| SLAInvokedIdName | nvarchar |
| MasterIdName | nvarchar |
| EntityImage | image |
| TransactionCurrencyIdName | nvarchar |
| EntitlementIdName | nvarchar |
| ModifiedByExternalPartyYomiName | nvarchar |
| CreatedByExternalPartyYomiName | nvarchar |
| ParentCaseIdName | nvarchar |
| KbArticleIdName | nvarchar |
| ContractIdName | nvarchar |
| EntityImage_URL | nvarchar |
| SubjectIdName | nvarchar |
| ResponsibleContactIdYomiName | nvarchar |
| FirstResponseByKPIIdName | nvarchar |
| PrimaryContactIdYomiName | nvarchar |
| ResolveByKPIIdName | nvarchar |
| SocialProfileIdName | nvarchar |
| ResponsibleContactIdName | nvarchar |
| PrimaryContactIdName | nvarchar |
| NumberOfChildIncidents | int |
| ProductIdName | nvarchar |
| CreatedByExternalPartyName | nvarchar |
| EntityImage_Timestamp | bigint |
| ModifiedByExternalPartyName | nvarchar |
| ContractDetailIdName | nvarchar |
| OwnerIdYomiName | nvarchar |
| OwnerIdDsc | int |
| OwnerIdType | int |
| OwningUser | uniqueidentifier |
| OwningTeam | uniqueidentifier |
| AccountId | uniqueidentifier |
| AccountIdName | nvarchar |
| AccountIdYomiName | nvarchar |
| ContactId | uniqueidentifier |
| ContactIdName | nvarchar |
| ContactIdYomiName | nvarchar |
| IncidentId | uniqueidentifier |
| CreatedBy | uniqueidentifier |
| ModifiedBy | uniqueidentifier |
| CreatedOnBehalfBy | uniqueidentifier |
| ModifiedOnBehalfBy | uniqueidentifier |
| OwningBusinessUnit | uniqueidentifier |
| VersionNumber | timestamp |
| EmailAddress | nvarchar |
| ImportSequenceNumber | int |
| OverriddenCreatedOn | datetime |
| TimeZoneRuleVersionNumber | int |
| UTCConversionTimeZoneCode | int |
| ProcessId | uniqueidentifier |
| StageId | uniqueidentifier |
| TraversedPath | nvarchar |
| ActivitiesComplete | bit |
| ActualServiceUnits | int |
| BilledServiceUnits | int |
| BlockedProfile | bit |
| CheckEmail | bit |
| ContractDetailId | uniqueidentifier |
| ContractId | uniqueidentifier |
| ContractServiceLevelCode | int |
| CustomerSatisfactionCode | int |
| EntitlementId | uniqueidentifier |
| SLAId | uniqueidentifier |
| FirstResponseSLAStatus | int |
| FollowupBy | datetime |
| FollowUpTaskCreated | bit |
| IncidentStageCode | int |
| IsDecrementing | bit |
| KbArticleId | uniqueidentifier |
| MessageTypeCode | int |
| ProductId | uniqueidentifier |
| ProductSerialNumber | nvarchar |
| ExistingCase | uniqueidentifier |
| ResolveBySLAStatus | int |
| ResponsibleContactId | uniqueidentifier |
| SentimentValue | float |
| InfluenceScore | float |
| ServiceStage | int |
| SeverityCode | int |
| SLAInvokedId | uniqueidentifier |
| SocialProfileId | uniqueidentifier |
| SubjectId | uniqueidentifier |
| MasterId | uniqueidentifier |
| ParentCaseId | uniqueidentifier |
| Merged | bit |
| RouteCase | bit |
| ResponseBy | datetime |
| CustomerContacted | bit |
| FirstResponseSent | bit |
| IsEscalated | bit |
| EscalatedOn | datetime |
| OnHoldTime | int |
| LastOnHoldTime | datetime |
| ResolveByKPIId | uniqueidentifier |
| FirstResponseByKPIId | uniqueidentifier |
| DecrementEntitlementTerm | bit |
| EntityImageId | uniqueidentifier |
| CustomerIdType | int |
| CustomerIdYomiName | nvarchar |
| ExchangeRate | decimal |
| TransactionCurrencyId | uniqueidentifier |
| CreatedByExternalParty | uniqueidentifier |
| ModifiedByExternalParty | uniqueidentifier |
| new_BillableTerms | int |
| new_WarningTime | bit |
| new_EstimateTheRequiredTime | int |
| new_estimateddeliverydate | datetime |
| new_CheckUpdate | bit |
| new_IdFactory | nvarchar |
| new_Checkopen | bit |
| new_amniat | nvarchar |
| new_FactoryCustomer | nvarchar |
| new_Entity_NameCustomer | nvarchar |
| new_IdTicketCustomer | nvarchar |
| new_Invoices | int |
| new_RefToClocky | nvarchar |
| new_ZamanSepariShodeh | int |
| new_userId | nvarchar |

## dbo.Account

مشتری/شرکت (Dynamics 365 Account). برای نگاشت CustomerId/CustomerIdName استفاده می‌شود.

تعداد کل ستون‌ها: 204

### ستون‌های کلیدی

| ستون | نوع داده | توضیح فارسی |
|---|---|---|
| AccountId | uniqueidentifier | شناسهٔ GUID یکتای مشتری (Account) |
| Name | nvarchar | نام مشتری/شرکت |
| AccountNumber | nvarchar | شماره حساب/کد مشتری |
| Telephone1 | nvarchar | تلفن اصلی مشتری |
| EMailAddress1 | nvarchar | ایمیل اصلی مشتری |
| StateCode | int | وضعیت مشتری (0=Active, 1=Inactive) |
| StatusCode | int | وضعیت تفصیلی مشتری |
| Revenue | money | درآمد سالانه مشتری (در صورت ثبت) |
| NumberOfEmployees | int | تعداد کارمندان مشتری (در صورت ثبت) |
| OwnerId | uniqueidentifier | شناسهٔ GUID مالک رکورد مشتری |
| OwnerIdName | nvarchar | نام نمایشی مالک رکورد مشتری |
| CreatedOn | datetime | تاریخ ایجاد رکورد مشتری (UTC) |
| ModifiedOn | datetime | تاریخ آخرین تغییر رکورد مشتری (UTC) |

### سایر ستون‌ها (بدون توضیح تفصیلی)

| ستون | نوع داده |
|---|---|
| OriginatingLeadIdName | nvarchar |
| OriginatingLeadIdYomiName | nvarchar |
| SLAInvokedIdName | nvarchar |
| CreatedByYomiName | nvarchar |
| CreatedByName | nvarchar |
| DefaultPriceLevelIdName | nvarchar |
| CreatedByExternalPartyYomiName | nvarchar |
| CreatedByExternalPartyName | nvarchar |
| EntityImage_Timestamp | bigint |
| EntityImage_URL | nvarchar |
| EntityImage | image |
| PrimaryContactIdName | nvarchar |
| PrimaryContactIdYomiName | nvarchar |
| TransactionCurrencyIdName | nvarchar |
| ModifiedByExternalPartyName | nvarchar |
| ModifiedByExternalPartyYomiName | nvarchar |
| PreferredEquipmentIdName | nvarchar |
| ModifiedOnBehalfByYomiName | nvarchar |
| ModifiedOnBehalfByName | nvarchar |
| PreferredSystemUserIdYomiName | nvarchar |
| PreferredSystemUserIdName | nvarchar |
| MasterAccountIdYomiName | nvarchar |
| MasterAccountIdName | nvarchar |
| TerritoryIdName | nvarchar |
| SLAName | nvarchar |
| ParentAccountIdName | nvarchar |
| ParentAccountIdYomiName | nvarchar |
| CreatedOnBehalfByName | nvarchar |
| CreatedOnBehalfByYomiName | nvarchar |
| PreferredServiceIdName | nvarchar |
| ModifiedByName | nvarchar |
| ModifiedByYomiName | nvarchar |
| Address1_AddressTypeCode | int |
| Address1_City | nvarchar |
| Address1_Composite | nvarchar |
| Address1_Country | nvarchar |
| Address1_County | nvarchar |
| Address1_AddressId | uniqueidentifier |
| Address1_Fax | nvarchar |
| Address1_FreightTermsCode | int |
| Address1_Latitude | float |
| Address1_Line1 | nvarchar |
| Address1_Line2 | nvarchar |
| Address1_Line3 | nvarchar |
| Address1_Longitude | float |
| Address1_Name | nvarchar |
| Address1_PostalCode | nvarchar |
| Address1_PostOfficeBox | nvarchar |
| Address1_PrimaryContactName | nvarchar |
| Address1_ShippingMethodCode | int |
| Address1_StateOrProvince | nvarchar |
| Address1_Telephone1 | nvarchar |
| Address1_Telephone2 | nvarchar |
| Address1_Telephone3 | nvarchar |
| Address1_UPSZone | nvarchar |
| Address1_UTCOffset | int |
| Address2_AddressTypeCode | int |
| Address2_City | nvarchar |
| Address2_Composite | nvarchar |
| Address2_Country | nvarchar |
| Address2_County | nvarchar |
| Address2_AddressId | uniqueidentifier |
| Address2_Fax | nvarchar |
| Address2_FreightTermsCode | int |
| Address2_Latitude | float |
| Address2_Line1 | nvarchar |
| Address2_Line2 | nvarchar |
| Address2_Line3 | nvarchar |
| Address2_Longitude | float |
| Address2_Name | nvarchar |
| Address2_PostalCode | nvarchar |
| Address2_PostOfficeBox | nvarchar |
| Address2_PrimaryContactName | nvarchar |
| Address2_ShippingMethodCode | int |
| Address2_StateOrProvince | nvarchar |
| Address2_Telephone1 | nvarchar |
| Address2_Telephone2 | nvarchar |
| Address2_Telephone3 | nvarchar |
| Address2_UPSZone | nvarchar |
| Address2_UTCOffset | int |
| OwnerIdYomiName | nvarchar |
| OwnerIdDsc | int |
| OwnerIdType | int |
| OwningUser | uniqueidentifier |
| OwningTeam | uniqueidentifier |
| AccountCategoryCode | int |
| CustomerSizeCode | int |
| PreferredContactMethodCode | int |
| CustomerTypeCode | int |
| AccountRatingCode | int |
| IndustryCode | int |
| TerritoryCode | int |
| AccountClassificationCode | int |
| BusinessTypeCode | int |
| OwningBusinessUnit | uniqueidentifier |
| TraversedPath | nvarchar |
| PaymentTermsCode | int |
| ShippingMethodCode | int |
| PrimaryContactId | uniqueidentifier |
| ParticipatesInWorkflow | bit |
| Description | nvarchar |
| SIC | nvarchar |
| OwnershipCode | int |
| MarketCap | money |
| SharesOutstanding | int |
| TickerSymbol | nvarchar |
| StockExchange | nvarchar |
| WebSiteURL | nvarchar |
| FtpSiteURL | nvarchar |
| EMailAddress2 | nvarchar |
| EMailAddress3 | nvarchar |
| DoNotPhone | bit |
| DoNotFax | bit |
| DoNotEMail | bit |
| Telephone2 | nvarchar |
| Fax | nvarchar |
| Telephone3 | nvarchar |
| DoNotPostalMail | bit |
| DoNotBulkEMail | bit |
| DoNotBulkPostalMail | bit |
| CreditLimit | money |
| CreditOnHold | bit |
| IsPrivate | bit |
| CreatedBy | uniqueidentifier |
| ModifiedBy | uniqueidentifier |
| VersionNumber | timestamp |
| ParentAccountId | uniqueidentifier |
| Aging30 | money |
| Aging60 | money |
| Aging90 | money |
| PreferredAppointmentDayCode | int |
| PreferredSystemUserId | uniqueidentifier |
| PreferredAppointmentTimeCode | int |
| Merged | bit |
| DoNotSendMM | bit |
| MasterId | uniqueidentifier |
| LastUsedInCampaign | datetime |
| ExchangeRate | decimal |
| UTCConversionTimeZoneCode | int |
| OverriddenCreatedOn | datetime |
| TimeZoneRuleVersionNumber | int |
| ImportSequenceNumber | int |
| TransactionCurrencyId | uniqueidentifier |
| CreditLimit_Base | money |
| Aging30_Base | money |
| Revenue_Base | money |
| Aging90_Base | money |
| MarketCap_Base | money |
| Aging60_Base | money |
| YomiName | nvarchar |
| CreatedOnBehalfBy | uniqueidentifier |
| ModifiedOnBehalfBy | uniqueidentifier |
| StageId | uniqueidentifier |
| ProcessId | uniqueidentifier |
| EntityImageId | uniqueidentifier |
| TimeSpentByMeOnEmailAndMeetings | nvarchar |
| CreatedByExternalParty | uniqueidentifier |
| ModifiedByExternalParty | uniqueidentifier |
| PrimarySatoriId | nvarchar |
| PrimaryTwitterId | nvarchar |
| SLAId | uniqueidentifier |
| SLAInvokedId | uniqueidentifier |
| OnHoldTime | int |
| LastOnHoldTime | datetime |
| FollowEmail | bit |
| MarketingOnly | bit |
| OriginatingLeadId | uniqueidentifier |
| DefaultPriceLevelId | uniqueidentifier |
| PreferredEquipmentId | uniqueidentifier |
| PreferredServiceId | uniqueidentifier |
| TerritoryId | uniqueidentifier |
| OpenDeals | int |
| OpenDeals_Date | datetime |
| OpenDeals_State | int |
| OpenRevenue | decimal |
| OpenRevenue_Base | decimal |
| OpenRevenue_Date | datetime |
| OpenRevenue_State | int |
| new_Address | nvarchar |
| new_Ostan | int |
| new_RasmiName | nvarchar |
| new_NationalCode | nvarchar |
| new_EghtesadCode | nvarchar |
| new_SabtNumber | nvarchar |
| TeamsFollowed | int |
| new_amniatwhatsappaccountfile | nvarchar |
| new_HaveAccountWhatsapp | bit |
| new_ManHour | money |
| new_manhour_Base | money |
| new_Man_Hour_Network | money |
| new_man_hour_network_Base | money |

## dbo.SystemUser

کاربر سیستم / کارشناس (Dynamics 365 SystemUser). برای نگاشت OwnerId/OwnerIdName استفاده می‌شود.

تعداد کل ستون‌ها: 152

### ستون‌های کلیدی

| ستون | نوع داده | توضیح فارسی |
|---|---|---|
| SystemUserId | uniqueidentifier | شناسهٔ GUID یکتای کاربر سیستم (کارشناس/مالک) |
| FullName | nvarchar | نام کامل کاربر سیستم |
| DomainName | nvarchar | نام کاربری دومین (ورود به سیستم) |
| InternalEMailAddress | nvarchar | ایمیل داخلی کاربر سیستم |
| IsDisabled | bit | پرچم بولی نشان‌دهندهٔ غیرفعال بودن کاربر |
| BusinessUnitId | uniqueidentifier | شناسهٔ GUID واحد سازمانی کاربر |
| Title | nvarchar | عنوان شغلی کاربر |

### سایر ستون‌ها (بدون توضیح تفصیلی)

| ستون | نوع داده |
|---|---|
| MobileOfflineProfileIdName | nvarchar |
| BusinessUnitIdName | nvarchar |
| ParentSystemUserIdName | nvarchar |
| CreatedByYomiName | nvarchar |
| ModifiedOnBehalfByName | nvarchar |
| DefaultMailboxName | nvarchar |
| SiteIdName | nvarchar |
| ModifiedByYomiName | nvarchar |
| CreatedOnBehalfByName | nvarchar |
| OrganizationIdName | nvarchar |
| EntityImage_Timestamp | bigint |
| EntityImage | image |
| ModifiedOnBehalfByYomiName | nvarchar |
| CreatedByName | nvarchar |
| QueueIdName | nvarchar |
| ModifiedByName | nvarchar |
| ParentSystemUserIdYomiName | nvarchar |
| TransactionCurrencyIdName | nvarchar |
| PositionIdName | nvarchar |
| TerritoryIdName | nvarchar |
| EntityImage_URL | nvarchar |
| CreatedOnBehalfByYomiName | nvarchar |
| Address1_AddressTypeCode | int |
| Address1_City | nvarchar |
| Address1_Composite | nvarchar |
| Address1_Country | nvarchar |
| Address1_County | nvarchar |
| Address1_Fax | nvarchar |
| Address1_AddressId | uniqueidentifier |
| Address1_Latitude | float |
| Address1_Line1 | nvarchar |
| Address1_Line2 | nvarchar |
| Address1_Line3 | nvarchar |
| Address1_Longitude | float |
| Address1_Name | nvarchar |
| Address1_PostalCode | nvarchar |
| Address1_PostOfficeBox | nvarchar |
| Address1_ShippingMethodCode | int |
| Address1_StateOrProvince | nvarchar |
| Address1_Telephone1 | nvarchar |
| Address1_Telephone2 | nvarchar |
| Address1_Telephone3 | nvarchar |
| Address1_UPSZone | nvarchar |
| Address1_UTCOffset | int |
| Address2_AddressTypeCode | int |
| Address2_City | nvarchar |
| Address2_Composite | nvarchar |
| Address2_Country | nvarchar |
| Address2_County | nvarchar |
| Address2_Fax | nvarchar |
| Address2_AddressId | uniqueidentifier |
| Address2_Latitude | float |
| Address2_Line1 | nvarchar |
| Address2_Line2 | nvarchar |
| Address2_Line3 | nvarchar |
| Address2_Longitude | float |
| Address2_Name | nvarchar |
| Address2_PostalCode | nvarchar |
| Address2_PostOfficeBox | nvarchar |
| Address2_ShippingMethodCode | int |
| Address2_StateOrProvince | nvarchar |
| Address2_Telephone1 | nvarchar |
| Address2_Telephone2 | nvarchar |
| Address2_Telephone3 | nvarchar |
| Address2_UPSZone | nvarchar |
| Address2_UTCOffset | int |
| OrganizationId | uniqueidentifier |
| ParentSystemUserId | uniqueidentifier |
| FirstName | nvarchar |
| Salutation | nvarchar |
| MiddleName | nvarchar |
| LastName | nvarchar |
| PersonalEMailAddress | nvarchar |
| NickName | nvarchar |
| JobTitle | nvarchar |
| MobileAlertEMail | nvarchar |
| PreferredEmailCode | int |
| HomePhone | nvarchar |
| MobilePhone | nvarchar |
| PreferredPhoneCode | int |
| PreferredAddressCode | int |
| PhotoUrl | nvarchar |
| PassportLo | int |
| CreatedOn | datetime |
| PassportHi | int |
| DisabledReason | nvarchar |
| ModifiedOn | datetime |
| CreatedBy | uniqueidentifier |
| EmployeeId | nvarchar |
| ModifiedBy | uniqueidentifier |
| GovernmentId | nvarchar |
| VersionNumber | timestamp |
| Skills | nvarchar |
| DisplayInServiceViews | bit |
| CalendarId | uniqueidentifier |
| ActiveDirectoryGuid | uniqueidentifier |
| SetupUser | bit |
| WindowsLiveID | nvarchar |
| IncomingEmailDeliveryMethod | int |
| OutgoingEmailDeliveryMethod | int |
| ImportSequenceNumber | int |
| AccessMode | int |
| InviteStatusCode | int |
| IsActiveDirectoryUser | bit |
| OverriddenCreatedOn | datetime |
| UTCConversionTimeZoneCode | int |
| TimeZoneRuleVersionNumber | int |
| YomiFullName | nvarchar |
| YomiLastName | nvarchar |
| YomiMiddleName | nvarchar |
| YomiFirstName | nvarchar |
| IsIntegrationUser | bit |
| DefaultFiltersPopulated | bit |
| CreatedOnBehalfBy | uniqueidentifier |
| QueueId | uniqueidentifier |
| ModifiedOnBehalfBy | uniqueidentifier |
| EmailRouterAccessApproval | int |
| TransactionCurrencyId | uniqueidentifier |
| ExchangeRate | decimal |
| CALType | int |
| IsLicensed | bit |
| IsSyncWithDirectory | bit |
| YammerEmailAddress | nvarchar |
| YammerUserId | nvarchar |
| DefaultMailbox | uniqueidentifier |
| UserLicenseType | int |
| EntityImageId | uniqueidentifier |
| ProcessId | uniqueidentifier |
| StageId | uniqueidentifier |
| IsEmailAddressApprovedByO365Admin | bit |
| PositionId | uniqueidentifier |
| TraversedPath | nvarchar |
| SharePointEmailAddress | nvarchar |
| MobileOfflineProfileId | uniqueidentifier |
| DefaultOdbFolderName | nvarchar |
| ApplicationId | uniqueidentifier |
| ApplicationIdUri | nvarchar |
| AzureActiveDirectoryObjectId | uniqueidentifier |
| IdentityId | int |
| LatestUpdateTime | datetime |
| UserPuid | nvarchar |
| TerritoryId | uniqueidentifier |
| SiteId | uniqueidentifier |
| msdyn_gdproptout | bit |
| new_PersonnelCode | nvarchar |
