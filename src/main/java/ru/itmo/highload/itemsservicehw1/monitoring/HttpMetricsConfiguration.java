package ru.itmo.highload.itemsservicehw1.monitoring;

import java.util.Set;

import io.micrometer.core.instrument.config.MeterFilter;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

@Configuration(proxyBeanMethods = false)
class HttpMetricsConfiguration {

    private static final Set<String> EXCLUDED_PATHS = Set.of("/health", "/metrics", "/handlers", "/error", "/**");

    @Bean
    MeterFilter businessRequestMetrics() {
        return MeterFilter.deny(id -> "http.server.requests".equals(id.getName())
                && !isBusinessPath(id.getTag("uri")));
    }

    static boolean isBusinessPath(String path) {
        return path != null && path.startsWith("/") && !EXCLUDED_PATHS.contains(path);
    }

}
