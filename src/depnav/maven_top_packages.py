"""Curated list of popular Maven/Gradle artifacts, balanced for popularity and diversity.

Format: 'groupId:artifactId' — standard Maven coordinate notation.
"""

TOP_MAVEN_PACKAGES: list[str] = [
    # Google / Android core
    "com.google.guava:guava",
    "com.google.code.gson:gson",
    "com.google.protobuf:protobuf-java",
    "com.google.auto.value:auto-value",
    "com.google.dagger:dagger",
    "com.google.errorprone:error_prone_core",
    "com.google.truth:truth",
    "com.google.inject:guice",
    "com.google.zxing:core",
    # Apache Commons
    "org.apache.commons:commons-lang3",
    "org.apache.commons:commons-collections4",
    "org.apache.commons:commons-io",
    "org.apache.commons:commons-math3",
    "org.apache.commons:commons-text",
    "org.apache.commons:commons-csv",
    "org.apache.commons:commons-compress",
    "commons-codec:commons-codec",
    "commons-logging:commons-logging",
    # Logging
    "org.slf4j:slf4j-api",
    "ch.qos.logback:logback-classic",
    "org.apache.logging.log4j:log4j-core",
    "org.apache.logging.log4j:log4j-api",
    # Testing
    "junit:junit",
    "org.junit.jupiter:junit-jupiter",
    "org.mockito:mockito-core",
    "org.assertj:assertj-core",
    "org.hamcrest:hamcrest",
    "org.testng:testng",
    "org.powermock:powermock-module-junit4",
    # Spring Framework
    "org.springframework:spring-core",
    "org.springframework:spring-context",
    "org.springframework:spring-web",
    "org.springframework:spring-webmvc",
    "org.springframework.boot:spring-boot",
    "org.springframework.boot:spring-boot-starter-web",
    "org.springframework.data:spring-data-jpa",
    "org.springframework.security:spring-security-core",
    # HTTP / networking
    "com.squareup.okhttp3:okhttp",
    "com.squareup.retrofit2:retrofit",
    "org.apache.httpcomponents:httpclient",
    "io.netty:netty-all",
    "com.squareup.okio:okio",
    # JSON / serialization
    "com.fasterxml.jackson.core:jackson-databind",
    "com.fasterxml.jackson.core:jackson-core",
    "org.json:json",
    "com.alibaba:fastjson",
    "com.squareup.moshi:moshi",
    # Database
    "com.h2database:h2",
    "mysql:mysql-connector-java",
    "org.postgresql:postgresql",
    "org.xerial:sqlite-jdbc",
    "org.mybatis:mybatis",
    "org.hibernate:hibernate-core",
    "com.zaxxer:HikariCP",
    "org.flywaydb:flyway-core",
    "org.jooq:jooq",
    "redis.clients:jedis",
    # Kotlin
    "org.jetbrains.kotlin:kotlin-stdlib",
    "org.jetbrains.kotlinx:kotlinx-coroutines-core",
    "org.jetbrains.kotlinx:kotlinx-serialization-json",
    "io.insert-koin:koin-core",
    # Reactive / async
    "io.reactivex.rxjava3:rxjava",
    "io.projectreactor:reactor-core",
    "io.reactivex.rxjava2:rxjava",
    # Android
    "androidx.appcompat:appcompat",
    "androidx.core:core-ktx",
    "androidx.recyclerview:recyclerview",
    "androidx.lifecycle:lifecycle-viewmodel-ktx",
    "androidx.lifecycle:lifecycle-livedata-ktx",
    "androidx.navigation:navigation-fragment-ktx",
    "androidx.room:room-runtime",
    "androidx.work:work-runtime-ktx",
    "com.google.android.material:material",
    "com.github.bumptech.glide:glide",
    "com.squareup.picasso:picasso",
    "io.coil-kt:coil",
    # gRPC / API
    "io.grpc:grpc-core",
    "io.swagger:swagger-core",
    "io.swagger.core.v3:swagger-core",
    # Validation / DI
    "javax.validation:validation-api",
    "jakarta.validation:jakarta.validation-api",
    "javax.inject:javax.inject",
    # Build / code generation
    "com.squareup:javapoet",
    "org.projectlombok:lombok",
    "com.google.auto.service:auto-service",
    "org.mapstruct:mapstruct",
    # Concurrency / messaging
    "org.apache.kafka:kafka-clients",
    "com.rabbitmq:amqp-client",
    # Utility
    "joda-time:joda-time",
    "org.apache.commons:commons-pool2",
    "com.google.code.findbugs:jsr305",
    "org.checkerframework:checker-qual",
    "io.vavr:vavr",
    # Bytecode / reflection
    "org.javassist:javassist",
    "cglib:cglib",
    "org.ow2.asm:asm",
    # Security
    "org.bouncycastle:bcprov-jdk18on",
    "com.auth0:java-jwt",
    "io.jsonwebtoken:jjwt-api",
    # Web / server
    "org.eclipse.jetty:jetty-server",
    "org.apache.tomcat.embed:tomcat-embed-core",
    "io.undertow:undertow-core",
    # Caching
    "com.github.ben-manes.caffeine:caffeine",
    "net.sf.ehcache:ehcache",
    # Template / view
    "org.thymeleaf:thymeleaf",
    "org.freemarker:freemarker",
    # Cloud
    "com.amazonaws:aws-java-sdk-core",
    "com.amazonaws:aws-java-sdk-s3",
    "software.amazon.awssdk:s3",
    # Misc popular
    "io.github.resilience4j:resilience4j-circuitbreaker",
    "io.micrometer:micrometer-core",
    "org.quartz-scheduler:quartz",
    "com.lmax:disruptor",
]
